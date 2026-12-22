"""
Model Context Protocol (MCP) Server for FlareGuard — ThermoVerify AI (mcp_server/server.py).

Exposes 4 deterministic & RAG tools and 1 live operational resource over FastMCP:
  Tools:
    1. verify_hotspot: Authenticated Stages 1-3 verification and audit persistence
    2. check_osm_facility: Evaluate WGS84 geodesic proximity to registered OSM facilities
    3. get_persistence_history: Compute 21-day DBSCAN persistence & MAD FRP Z-score
    4. retrieve_emergency_sop: Query citation-grounded NDMA chemical/refinery/wildfire SOPs
  Resource:
    - flareguard://stats/summary: Live JSON summary of monitored facilities & suppression KPIs
"""

import json
import os
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from sqlalchemy import func, select

from app.core.security import decode_access_token_claims
from app.db.base import Base
from app.db.models import Facility, ThermalHotspot, VerificationEvent
from app.db.session import SessionLocal
from app.engine import (
    evaluate_spatial_context,
    evaluate_temporal_persistence,
    verify_and_persist_hotspot,
)
from app.rag import get_default_retriever, query_sop_copilot
from app.schemas.telemetry import HotspotIngestRequest
from data.seed import DATA_DIR, seed_facilities

mcp = MCPServer("FlareGuard-ThermoVerify")


def _open_initialized_session():
    """Ensure core tables and baseline facilities exist before serving MCP calls."""
    db = SessionLocal()
    Base.metadata.create_all(bind=db.get_bind())
    if (db.scalar(select(func.count(Facility.id))) or 0) == 0:
        seed_facilities(db, DATA_DIR / "osm_facilities.json")
        db.commit()
    return db


@mcp.tool()
def verify_hotspot(
    latitude: float,
    longitude: float,
    frp_mw: float,
    brightness_k: float = 350.0,
    confidence: int = 85,
    satellite: str = "VIIRS_SNPP",
    acquired_at_iso: str | None = None,
    access_token: str = "",
) -> dict[str, Any]:
    """Run authenticated Stages 1-3 verification on a thermal hotspot and persist to DB."""
    resolved_token = (os.getenv("FLAREGUARD_MCP_TOKEN", "") or access_token).strip()
    if not resolved_token:
        raise PermissionError(
            "Authentication required: set FLAREGUARD_MCP_TOKEN in the MCP server environment."
        )
    try:
        decode_access_token_claims(resolved_token)
    except HTTPException as exc:
        raise PermissionError(f"Unauthorized MCP write request: {exc.detail}") from exc

    acq_dt = (
        datetime.fromisoformat(acquired_at_iso.replace("Z", "+00:00"))
        if acquired_at_iso
        else datetime.now(UTC)
    )
    payload = HotspotIngestRequest(
        latitude=latitude,
        longitude=longitude,
        frp_mw=frp_mw,
        brightness_k=brightness_k,
        confidence=confidence,
        satellite=satellite,
        acquired_at=acq_dt,
    )

    db = _open_initialized_session()
    try:
        out = verify_and_persist_hotspot(db=db, payload=payload)
        return {
            "hotspot_id": out.hotspot.id,
            "event_id": out.event.id,
            "facility_id": out.event.facility_id,
            "classification": out.event.classification,
            "distance_to_facility_m": (
                float(out.event.distance_to_facility_m)
                if out.event.distance_to_facility_m is not None
                else None
            ),
            "is_within_safety_buffer": bool(out.event.is_within_safety_buffer),
            "persistence_ratio": float(out.event.persistence_ratio),
            "frp_zscore": float(out.event.frp_zscore),
            "alert_suppressed": bool(out.event.alert_suppressed),
            "rule_triggered": out.event.rule_triggered,
            "rationale": out.decision.rationale,
        }
    finally:
        db.close()


@mcp.tool()
def check_osm_facility(
    latitude: float,
    longitude: float,
    buffer_meters: float = 500.0,
) -> dict[str, Any]:
    """Check whether (latitude, longitude) falls inside or within buffer_meters of an OSM plant."""
    db = _open_initialized_session()
    try:
        facilities = list(db.scalars(select(Facility)).all())
        spatial = evaluate_spatial_context(
            latitude=latitude,
            longitude=longitude,
            facilities=facilities,
            buffer_meters=buffer_meters,
        )
        return {
            "matched_facility_id": spatial.facility.id if spatial.facility else None,
            "matched_facility_name": spatial.facility.name if spatial.facility else None,
            "facility_type": spatial.facility.facility_type if spatial.facility else None,
            "distance_to_facility_m": (
                float(spatial.distance_to_facility_m)
                if spatial.distance_to_facility_m is not None
                else None
            ),
            "is_inside_polygon": bool(spatial.is_inside_polygon),
            "is_within_safety_buffer": bool(spatial.is_within_safety_buffer),
        }
    finally:
        db.close()


@mcp.tool()
def get_persistence_history(
    latitude: float,
    longitude: float,
    frp_mw: float,
    lookback_days: int = 21,
) -> dict[str, Any]:
    """Evaluate 21-day DBSCAN spatial-temporal persistence and MAD FRP Z-score at coordinates."""
    now_utc = datetime.now(UTC)
    probe = ThermalHotspot(
        id="PROBE-TEMP",
        latitude=latitude,
        longitude=longitude,
        frp_mw=frp_mw,
        brightness_k=340.0,
        confidence=85,
        satellite="VIIRS_SNPP",
        acquired_at=now_utc,
    )

    db = _open_initialized_session()
    try:
        history = list(db.scalars(select(ThermalHotspot)).all())
        metrics = evaluate_temporal_persistence(
            target=probe,
            historical_hotspots=history,
            lookback_days=lookback_days,
        )
        return {
            "persistence_ratio": float(metrics.persistence_ratio),
            "cluster_detection_count": int(metrics.cluster_detection_count),
            "active_days_count": int(metrics.active_days_count),
            "lookback_days": int(metrics.lookback_days),
            "frp_zscore": float(metrics.frp_zscore),
            "baseline_median_frp_mw": (
                float(metrics.baseline_median_frp_mw)
                if metrics.baseline_median_frp_mw is not None
                else None
            ),
        }
    finally:
        db.close()


@mcp.tool()
async def retrieve_emergency_sop(query: str, top_k: int = 3) -> dict[str, Any]:
    """Retrieve page-cited NDMA industrial fire, refinery, thermal, or wildfire SOP guidance."""
    retriever = get_default_retriever()
    res = await query_sop_copilot(query=query, retriever=retriever, top_k=top_k)
    return {
        "query": res.query,
        "answer": res.answer,
        "abstained": bool(res.abstained),
        "model_used": res.model_used,
        "latency_ms": float(res.latency_ms),
        "citations": [
            {
                "doc_id": c.doc_id,
                "page_number": int(c.page_number),
                "section_title": c.section_title,
                "excerpt": c.excerpt,
            }
            for c in res.citations
        ],
    }


@mcp.resource("flareguard://stats/summary")
def get_stats_summary_resource() -> str:
    """Expose live JSON operational metrics and false-positive suppression KPIs."""
    db = _open_initialized_session()
    try:
        facilities_count = db.scalar(select(func.count(Facility.id))) or 0
        events_count = db.scalar(select(func.count(VerificationEvent.id))) or 0
        confirmed_count = (
            db.scalar(
                select(func.count(VerificationEvent.id)).where(
                    VerificationEvent.classification == "CONFIRMED_INDUSTRIAL_ANOMALY"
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
        rate = round((suppressed_count / events_count) * 100.0, 2) if events_count else 0.0
        return json.dumps(
            {
                "facilities_monitored": int(facilities_count),
                "total_events": int(events_count),
                "confirmed_anomalies": int(confirmed_count),
                "suppressed_false_positives": int(suppressed_count),
                "suppression_rate_pct": float(rate),
            },
            indent=2,
        )
    finally:
        db.close()


if __name__ == "__main__":
    mcp.run()
