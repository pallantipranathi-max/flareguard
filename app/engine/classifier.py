"""
Stage 3: Deterministic 4-Class Industrial Fire Rule Engine (app/engine/classifier.py).

Combines Stage 1 spatial attribution and Stage 2 temporal persistence / MAD FRP Z-score
into an auditable, deterministic classification verdict with explicit rule IDs and rationale.
"""

from dataclasses import dataclass

from app.db.models import ThermalHotspot
from app.engine.persistence import PersistenceMetrics
from app.engine.spatial import SpatialContext


@dataclass(frozen=True)
class ClassificationDecision:
    """Auditable deterministic verdict produced by the Stage 3 rule engine."""

    verdict: str
    severity: str
    confidence_score: float
    rule_id: str
    rationale: str


def classify_hotspot(
    hotspot: ThermalHotspot,
    spatial: SpatialContext,
    persistence: PersistenceMetrics,
) -> ClassificationDecision:
    """Classify a thermal hotspot into one of four deterministic operational verdicts."""
    # Rule 4: Outside all registered industrial polygons and 500m safety buffers
    if not spatial.is_within_safety_buffer or spatial.facility is None:
        distance_note = (
            f"{spatial.distance_to_facility_m:.0f}m from nearest registered facility"
            if spatial.distance_to_facility_m is not None
            else "no registered industrial facilities in region"
        )
        return ClassificationDecision(
            verdict="NON_INDUSTRIAL_WILDFIRE_OR_NOISE",
            severity="INFO",
            confidence_score=0.92,
            rule_id="RULE_04_OUTSIDE_INDUSTRIAL_ZONE",
            rationale=(
                "Thermal detection lies outside all industrial safety buffers "
                f"({distance_note})."
            ),
        )

    facility_label = f"{spatial.facility.name} ({spatial.facility.id})"
    location_phrase = (
        "inside facility polygon"
        if spatial.is_inside_polygon
        else f"{spatial.distance_to_facility_m:.0f}m within safety buffer"
    )

    # Rule 1: Sudden non-recurring high-FRP fire OR extreme thermal surge inside a flare cluster
    is_sudden_high_energy = persistence.persistence_ratio < 0.30 and (
        persistence.frp_zscore >= 2.5 or hotspot.frp_mw >= 80.0
    )
    is_extreme_cluster_spike = persistence.frp_zscore >= 3.5

    if is_sudden_high_energy or is_extreme_cluster_spike:
        confidence = min(0.99, round(0.78 + (hotspot.confidence / 100.0) * 0.20, 2))
        return ClassificationDecision(
            verdict="CONFIRMED_INDUSTRIAL_ANOMALY",
            severity="HIGH",
            confidence_score=confidence,
            rule_id="RULE_01_FACILITY_THERMAL_ANOMALY",
            rationale=(
                f"Confirmed industrial thermal anomaly {location_phrase} at {facility_label}: "
                f"FRP={hotspot.frp_mw:.1f} MW, MAD Z-score={persistence.frp_zscore:.2f}, "
                f"21d persistence={persistence.persistence_ratio:.2f}."
            ),
        )

    # Rule 2: Recurring multi-day thermal source at normal baseline FRP (routine gas flaring)
    if persistence.persistence_ratio >= 0.30:
        return ClassificationDecision(
            verdict="ROUTINE_INDUSTRIAL_FLARE",
            severity="LOW",
            confidence_score=0.90,
            rule_id="RULE_02_ROUTINE_GAS_FLARE",
            rationale=(
                f"Recurring thermal signature {location_phrase} at {facility_label} "
                f"(21d persistence={persistence.persistence_ratio:.2f}, "
                f"MAD Z-score={persistence.frp_zscore:.2f}) matches routine gas flaring."
            ),
        )

    # Rule 3: Low-persistence, low/moderate FRP detection within facility proximity buffer
    return ClassificationDecision(
        verdict="BUFFER_ZONE_WATCH",
        severity="MEDIUM",
        confidence_score=0.72,
        rule_id="RULE_03_BUFFER_PROXIMITY_WATCH",
        rationale=(
            f"Low-persistence moderate thermal reading ({hotspot.frp_mw:.1f} MW, "
            f"Z-score={persistence.frp_zscore:.2f}) {location_phrase} at {facility_label}; "
            "flagged for monitoring."
        ),
    )
