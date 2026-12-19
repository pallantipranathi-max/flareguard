"""
Operational REST API routes for thermal hotspot verification, GeoJSON facilities, and KPIs.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query, status
from shapely import wkt
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.security import verify_access_token
from app.db.models import Facility, ThermalHotspot, VerificationEvent
from app.db.session import get_db
from app.engine import verify_and_persist_hotspot
from app.rag import HybridSOPRetriever, get_default_retriever, query_sop_copilot
from app.schemas.rag import SOPCitationResponse, SOPQueryResponse
from app.schemas.telemetry import HotspotIngestRequest
from app.schemas.verification import (
    BatchVerifyRequest,
    BatchVerifyResponse,
    FirmsIngestRequest,
    GeoJSONFeatureCollection,
    SystemStatsResponse,
    VerificationEventResponse,
)
from app.services.firms_client import fetch_live_firms_hotspots, parse_firms_csv

router = APIRouter(
    prefix="/api/v1",
    tags=["Verification & Telemetry"],
    dependencies=[Depends(verify_access_token)],
)


@router.post("/verify", response_model=VerificationEventResponse)
async def verify_single_hotspot(
    payload: HotspotIngestRequest,
    include_sop: bool = Query(default=True, description="Attach NDMA SOP guidance on anomalies"),
    db: Session = Depends(get_db),
    retriever: HybridSOPRetriever = Depends(get_default_retriever),
) -> VerificationEventResponse:
    """Run Stages 1-3 deterministic verification on a satellite hotspot and persist audit record."""
    out = await run_in_threadpool(verify_and_persist_hotspot, db=db, payload=payload)

    sop_payload: SOPQueryResponse | None = None
    if include_sop and out.event.classification == "CONFIRMED_INDUSTRIAL_ANOMALY":
        facility_context = (
            f"{out.spatial.facility.name} ({out.spatial.facility.facility_type})"
            if out.spatial.facility is not None
            else "industrial facility"
        )
        sop_query = (
            f"Emergency response and exclusion zone SOP for {facility_context} "
            f"thermal fire anomaly FRP {out.hotspot.frp_mw:.1f} MW"
        )
        sop_res = await query_sop_copilot(query=sop_query, retriever=retriever, top_k=2)
        sop_payload = SOPQueryResponse(
            query=sop_res.query,
            answer=sop_res.answer,
            abstained=sop_res.abstained,
            citations=[SOPCitationResponse(**asdict(c)) for c in sop_res.citations],
            model_used=sop_res.model_used,
            latency_ms=sop_res.latency_ms,
            prompt_tokens=sop_res.prompt_tokens,
            completion_tokens=sop_res.completion_tokens,
        )

    return VerificationEventResponse(
        id=out.event.id,
        hotspot_id=out.event.hotspot_id,
        facility_id=out.event.facility_id,
        classification=out.event.classification,
        distance_to_facility_m=out.event.distance_to_facility_m,
        is_within_safety_buffer=out.event.is_within_safety_buffer,
        persistence_ratio=out.event.persistence_ratio,
        frp_zscore=out.event.frp_zscore,
        alert_suppressed=out.event.alert_suppressed,
        rule_triggered=out.event.rule_triggered,
        rationale=out.decision.rationale,
        sop_copilot=sop_payload,
        created_at=out.event.created_at,
    )


@router.post("/verify/batch", response_model=BatchVerifyResponse)
async def verify_hotspot_batch(
    payload: BatchVerifyRequest,
    db: Session = Depends(get_db),
    retriever: HybridSOPRetriever = Depends(get_default_retriever),
) -> BatchVerifyResponse:
    """Verify a batch of up to 100 satellite thermal hotspots in sequence."""
    results: list[VerificationEventResponse] = []
    for item in payload.hotspots:
        res = await verify_single_hotspot(
            payload=item,
            include_sop=payload.include_sop_for_anomalies,
            db=db,
            retriever=retriever,
        )
        results.append(res)

    confirmed = sum(1 for r in results if r.classification == "CONFIRMED_INDUSTRIAL_ANOMALY")
    suppressed = sum(1 for r in results if r.alert_suppressed)
    return BatchVerifyResponse(
        total_processed=len(results),
        confirmed_anomalies=confirmed,
        suppressed_count=suppressed,
        results=results,
    )


@router.post("/ingest/firms", response_model=BatchVerifyResponse)
async def ingest_firms_telemetry(
    payload: FirmsIngestRequest,
    db: Session = Depends(get_db),
    retriever: HybridSOPRetriever = Depends(get_default_retriever),
) -> BatchVerifyResponse:
    """Ingest raw NASA FIRMS CSV text or fetch live satellite hotspots (max 100 per call)."""
    if payload.csv_text is not None:
        hotspots = parse_firms_csv(payload.csv_text)
    else:
        hotspots = await fetch_live_firms_hotspots(bbox=payload.bbox, days=payload.days)

    if len(hotspots) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"FIRMS feed returned {len(hotspots)} rows; maximum 100 rows allowed per ingest."
            ),
        )

    batch_req = BatchVerifyRequest(
        hotspots=hotspots,
        include_sop_for_anomalies=payload.include_sop_for_anomalies,
    )
    return await verify_hotspot_batch(payload=batch_req, db=db, retriever=retriever)


@router.get("/hotspots", response_model=list[VerificationEventResponse])
def list_verification_events(
    classification: str | None = Query(default=None),
    alert_suppressed: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[VerificationEventResponse]:
    """List verified thermal hotspot events ordered from newest to oldest."""
    stmt = select(VerificationEvent).order_by(VerificationEvent.created_at.desc()).limit(limit)
    if classification is not None:
        stmt = stmt.where(VerificationEvent.classification == classification)
    if alert_suppressed is not None:
        stmt = stmt.where(VerificationEvent.alert_suppressed == alert_suppressed)

    events = list(db.scalars(stmt).all())
    return [VerificationEventResponse.model_validate(evt) for evt in events]


@router.get("/facilities", response_model=GeoJSONFeatureCollection)
def list_facilities_geojson(db: Session = Depends(get_db)) -> GeoJSONFeatureCollection:
    """Return all registered OpenStreetMap industrial polygons as a GeoJSON FeatureCollection."""
    facilities = list(db.scalars(select(Facility)).all())
    features = []
    for fac in facilities:
        geom = wkt.loads(fac.polygon_wkt).__geo_interface__
        features.append(
            {
                "type": "Feature",
                "id": fac.id,
                "geometry": geom,
                "properties": {
                    "id": fac.id,
                    "name": fac.name,
                    "facility_type": fac.facility_type,
                    "region": fac.region,
                    "centroid_lat": fac.centroid_lat,
                    "centroid_lon": fac.centroid_lon,
                    "expected_flare_frp_mw": fac.expected_flare_frp_mw,
                },
            }
        )
    return GeoJSONFeatureCollection(features=features)


@router.get("/stats", response_model=SystemStatsResponse)
def get_system_stats(db: Session = Depends(get_db)) -> SystemStatsResponse:
    """Return operational verification counts and false-positive suppression KPIs."""
    facilities_count = db.scalar(select(func.count(Facility.id))) or 0
    hotspots_count = db.scalar(select(func.count(ThermalHotspot.id))) or 0
    events_count = db.scalar(select(func.count(VerificationEvent.id))) or 0
    confirmed_count = (
        db.scalar(
            select(func.count(VerificationEvent.id)).where(
                VerificationEvent.classification == "CONFIRMED_INDUSTRIAL_ANOMALY"
            )
        )
        or 0
    )
    watch_count = (
        db.scalar(
            select(func.count(VerificationEvent.id)).where(
                VerificationEvent.classification == "BUFFER_ZONE_WATCH"
            )
        )
        or 0
    )
    suppressed_count = (
        db.scalar(
            select(func.count(VerificationEvent.id)).where(
                VerificationEvent.alert_suppressed.is_(True)
            )
        )
        or 0
    )
    suppression_rate = round((suppressed_count / events_count) * 100.0, 2) if events_count else 0.0

    return SystemStatsResponse(
        facilities_monitored=int(facilities_count),
        total_hotspots=int(hotspots_count),
        total_events=int(events_count),
        confirmed_anomalies=int(confirmed_count),
        buffer_watches=int(watch_count),
        suppressed_false_positives=int(suppressed_count),
        suppression_rate_pct=suppression_rate,
    )
