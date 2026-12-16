"""
End-to-End 3-Stage Deterministic Verification Pipeline (app/engine/pipeline.py).

Orchestrates:
  Stage 1: WGS84 geodesic spatial context attribution against OSM industrial polygons
  Stage 2: 21-day Haversine DBSCAN persistence & MAD Modified Z-Score anomaly detection
  Stage 3: Deterministic 4-class industrial fire rule engine & false-alarm suppression
Persists the ThermalHotspot and VerificationEvent atomically to SQLAlchemy.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import Facility, ThermalHotspot, VerificationEvent
from app.engine.classifier import ClassificationDecision, classify_hotspot
from app.engine.persistence import PersistenceMetrics, _ensure_utc, evaluate_temporal_persistence
from app.engine.spatial import SpatialContext, evaluate_spatial_context
from app.schemas.hotspot import HotspotIngestRequest

logger = get_logger(__name__)

SUPPRESSED_VERDICTS = frozenset(
    {
        "ROUTINE_INDUSTRIAL_FLARE",
        "NON_INDUSTRIAL_WILDFIRE_OR_NOISE",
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


def verify_and_persist_hotspot(
    db: Session,
    payload: HotspotIngestRequest,
    buffer_meters: float = 500.0,
    lookback_days: int = 21,
) -> PipelineVerificationOutput:
    """Execute Stages 1-3 on an incoming hotspot payload and persist records atomically."""
    facilities = list(db.scalars(select(Facility)).all())

    # 1. Persist incoming satellite detection
    hotspot_id = f"HS-{uuid.uuid4().hex[:12].upper()}"
    hotspot = ThermalHotspot(
        id=hotspot_id,
        latitude=payload.latitude,
        longitude=payload.longitude,
        frp_mw=payload.frp_mw,
        brightness_k=payload.brightness_k,
        confidence=payload.confidence,
        satellite=payload.satellite,
        acquired_at=_ensure_utc(payload.acquired_at),
    )
    db.add(hotspot)
    db.flush()

    # 2. Stage 1: Geodesic spatial attribution
    spatial = evaluate_spatial_context(
        latitude=hotspot.latitude,
        longitude=hotspot.longitude,
        facilities=facilities,
        buffer_meters=buffer_meters,
    )

    # 3. Stage 2: 21-day temporal persistence & MAD FRP Z-score
    window_start = _ensure_utc(hotspot.acquired_at) - timedelta(days=lookback_days)
    historical_hotspots = list(
        db.scalars(
            select(ThermalHotspot).where(
                ThermalHotspot.id != hotspot.id,
                ThermalHotspot.acquired_at >= window_start,
                ThermalHotspot.acquired_at <= hotspot.acquired_at,
            )
        ).all()
    )
    facility_baseline = (
        spatial.facility.expected_flare_frp_mw if spatial.facility is not None else None
    )
    persistence = evaluate_temporal_persistence(
        target=hotspot,
        historical_hotspots=historical_hotspots,
        lookback_days=lookback_days,
        facility_baseline_frp_mw=facility_baseline,
    )

    # 4. Stage 3: Deterministic 4-class rule classification
    decision = classify_hotspot(hotspot=hotspot, spatial=spatial, persistence=persistence)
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
