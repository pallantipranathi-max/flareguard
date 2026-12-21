"""
End-to-End 3-Stage Deterministic Verification Pipeline (app/engine/pipeline.py).

Orchestrates:
  Stage 1: WGS84 geodesic spatial context attribution against industrial polygons
  Stage 2: 21-day Haversine DBSCAN persistence & MAD Modified Z-Score anomaly detection
  Stage 3: Deterministic industrial fire rule engine & false-alarm suppression
Persists the ThermalHotspot and VerificationEvent atomically to SQLAlchemy.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Facility, ThermalHotspot, VerificationEvent
from app.engine.classifier import ClassificationDecision, classify_hotspot
from app.engine.persistence import PersistenceMetrics, _ensure_utc, evaluate_temporal_persistence
from app.engine.spatial import SpatialContext, evaluate_spatial_context
from app.schemas.telemetry import HotspotIngestRequest

logger = logging.getLogger(__name__)

# ~0.25 degrees (~27 km) SQL pre-filter window around target detection before 1.5 km DBSCAN
BBOX_PREFILTER_DEG = 0.25

# ~0.50 degrees (~55 km) SQL pre-filter window for candidate industrial facilities
FACILITY_BBOX_PREFILTER_DEG = 0.50

SUPPRESSED_VERDICTS = frozenset(
    {
        "ROUTINE_INDUSTRIAL_FLARE",
        "NON_INDUSTRIAL_WILDFIRE_OR_NOISE",
        "UNVERIFIED_LOW_CONFIDENCE",
    }
)


@dataclass(frozen=True)
class PipelineVerificationOutput:
    """Complete output bundle returned after running Stages 1-3 on a thermal hotspot."""

    hotspot: ThermalHotspot
    event: VerificationEvent
    spatial: SpatialContext
    persistence: PersistenceMetrics
    decision: ClassificationDecision


def _load_candidate_facilities(
    db: Session,
    latitude: float,
    longitude: float,
) -> list[Facility]:
    """Load facilities within a generous bounding box around the target coordinate."""
    return list(
        db.scalars(
            select(Facility).where(
                Facility.centroid_lat >= latitude - FACILITY_BBOX_PREFILTER_DEG,
                Facility.centroid_lat <= latitude + FACILITY_BBOX_PREFILTER_DEG,
                Facility.centroid_lon >= longitude - FACILITY_BBOX_PREFILTER_DEG,
                Facility.centroid_lon <= longitude + FACILITY_BBOX_PREFILTER_DEG,
            )
        ).all()
    )


def verify_and_persist_hotspot(
    db: Session,
    payload: HotspotIngestRequest,
    buffer_meters: float | None = None,
    lookback_days: int | None = None,
) -> PipelineVerificationOutput:
    """Execute Stages 1-3 on an incoming hotspot payload and persist records atomically."""
    settings = get_settings()
    effective_buffer_m = (
        buffer_meters if buffer_meters is not None else settings.SAFETY_BUFFER_METERS
    )
    effective_lookback_days = (
        lookback_days if lookback_days is not None else settings.PERSISTENCE_WINDOW_DAYS
    )
    min_confidence = settings.MIN_CONFIDENCE_THRESHOLD
    acquired_utc = _ensure_utc(payload.acquired_at)

    # Bounding-box pre-filter for facilities instead of loading the entire table
    facilities = _load_candidate_facilities(
        db=db,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )

    # 0. Deduplicate identical satellite detections (B1 + B2: symmetric 5-decimal rounding)
    lat_rounded = round(payload.latitude, 5)
    lon_rounded = round(payload.longitude, 5)
    existing_hotspot = db.scalar(
        select(ThermalHotspot).where(
            ThermalHotspot.satellite == payload.satellite,
            ThermalHotspot.acquired_at == acquired_utc,
            func.round(ThermalHotspot.latitude, 5) == lat_rounded,
            func.round(ThermalHotspot.longitude, 5) == lon_rounded,
        )
    )
    if existing_hotspot is not None:
        existing_event = db.scalar(
            select(VerificationEvent).where(VerificationEvent.hotspot_id == existing_hotspot.id)
        )
        if existing_event is not None:
            spatial = evaluate_spatial_context(
                latitude=existing_hotspot.latitude,
                longitude=existing_hotspot.longitude,
                facilities=facilities,
                buffer_meters=effective_buffer_m,
            )
            persistence = PersistenceMetrics(
                persistence_ratio=existing_event.persistence_ratio,
                cluster_detection_count=1,
                active_days_count=1,
                lookback_days=effective_lookback_days,
                frp_zscore=existing_event.frp_zscore,
                baseline_median_frp_mw=(
                    spatial.facility.expected_flare_frp_mw if spatial.facility else None
                ),
            )
            decision = classify_hotspot(
                hotspot=existing_hotspot,
                spatial=spatial,
                persistence=persistence,
                min_confidence=min_confidence,
            )
            return PipelineVerificationOutput(
                hotspot=existing_hotspot,
                event=existing_event,
                spatial=spatial,
                persistence=persistence,
                decision=decision,
            )
        # Reuse the existing hotspot record if an earlier transaction left it without an event
        hotspot = existing_hotspot
    else:
        # 1. Persist incoming satellite detection
        hotspot = ThermalHotspot(
            id=f"HS-{uuid.uuid4().hex[:12].upper()}",
            latitude=payload.latitude,
            longitude=payload.longitude,
            frp_mw=payload.frp_mw,
            brightness_k=payload.brightness_k,
            confidence=payload.confidence,
            satellite=payload.satellite,
            acquired_at=acquired_utc,
        )
        db.add(hotspot)
        db.flush()

    # 2. Stage 1: Geodesic spatial attribution
    spatial = evaluate_spatial_context(
        latitude=hotspot.latitude,
        longitude=hotspot.longitude,
        facilities=facilities,
        buffer_meters=effective_buffer_m,
    )

    # 3. Stage 2: 21-day bounding-box filtered persistence & MAD FRP Z-score
    window_start = acquired_utc - timedelta(days=effective_lookback_days)
    prior_anomaly_ids = frozenset(
        db.scalars(
            select(VerificationEvent.hotspot_id).where(
                VerificationEvent.classification == "CONFIRMED_INDUSTRIAL_ANOMALY"
            )
        ).all()
    )
    historical_hotspots = list(
        db.scalars(
            select(ThermalHotspot).where(
                ThermalHotspot.id != hotspot.id,
                ThermalHotspot.acquired_at >= window_start,
                ThermalHotspot.acquired_at <= hotspot.acquired_at,
                ThermalHotspot.latitude >= hotspot.latitude - BBOX_PREFILTER_DEG,
                ThermalHotspot.latitude <= hotspot.latitude + BBOX_PREFILTER_DEG,
                ThermalHotspot.longitude >= hotspot.longitude - BBOX_PREFILTER_DEG,
                ThermalHotspot.longitude <= hotspot.longitude + BBOX_PREFILTER_DEG,
            )
        ).all()
    )
    facility_baseline = (
        spatial.facility.expected_flare_frp_mw if spatial.facility is not None else None
    )
    persistence = evaluate_temporal_persistence(
        target=hotspot,
        historical_hotspots=historical_hotspots,
        lookback_days=effective_lookback_days,
        facility_baseline_frp_mw=facility_baseline,
        min_confidence=min_confidence,
        exclude_ids=prior_anomaly_ids,
    )

    # 4. Stage 3: Deterministic rule classification
    decision = classify_hotspot(
        hotspot=hotspot,
        spatial=spatial,
        persistence=persistence,
        min_confidence=min_confidence,
    )
    alert_suppressed = decision.verdict in SUPPRESSED_VERDICTS

    event = VerificationEvent(
        id=f"EVT-{uuid.uuid4().hex[:12].upper()}",
        hotspot_id=hotspot.id,
        facility_id=spatial.facility.id if spatial.facility is not None else None,
        classification=decision.verdict,
        distance_to_facility_m=spatial.distance_to_facility_m,
        is_within_safety_buffer=spatial.is_within_safety_buffer,
        persistence_ratio=persistence.persistence_ratio,
        frp_zscore=persistence.frp_zscore,
        alert_suppressed=alert_suppressed,
        rule_triggered=decision.rule_id,
    )
    db.add(event)
    db.commit()
    db.refresh(hotspot)
    db.refresh(event)

    logger.info(
        "Verified hotspot %s -> %s (rule=%s, suppressed=%s)",
        hotspot.id,
        event.classification,
        event.rule_triggered,
        event.alert_suppressed,
    )

    return PipelineVerificationOutput(
        hotspot=hotspot,
        event=event,
        spatial=spatial,
        persistence=persistence,
        decision=decision,
    )
