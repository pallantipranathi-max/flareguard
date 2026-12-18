"""
Unit tests for Stage 3 deterministic 4-class rule engine (app/engine/classifier.py).
"""

from datetime import UTC, datetime

import pytest

from app.db.models import Facility, ThermalHotspot
from app.engine.classifier import classify_hotspot
from app.engine.persistence import PersistenceMetrics
from app.engine.spatial import SpatialContext


def _facility() -> Facility:
    return Facility(
        id="OSM-JAMNAGAR-RIL",
        name="Reliance Jamnagar Refinery Complex",
        facility_type="petroleum_refinery",
        region="Gujarat",
        centroid_lat=22.3450,
        centroid_lon=69.8520,
        polygon_wkt="POLYGON((69.84 22.34, 69.86 22.34, 69.86 22.35, 69.84 22.35, 69.84 22.34))",
        expected_flare_frp_mw=45.0,
    )


def _hotspot(frp_mw: float) -> ThermalHotspot:
    return ThermalHotspot(
        id="HS-TEST-1",
        latitude=22.3450,
        longitude=69.8520,
        frp_mw=frp_mw,
        brightness_k=340.0,
        confidence=90,
        satellite="VIIRS_SNPP",
        acquired_at=datetime(2026, 12, 16, 9, 0, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    (
        "frp_mw",
        "within_buffer",
        "is_inside",
        "persistence_ratio",
        "frp_zscore",
        "expected_verdict",
        "expected_severity",
        "expected_rule_id",
    ),
    [
        # Rule 1a: Sudden non-recurring high-FRP industrial fire
        (
            165.0,
            True,
            True,
            0.05,
            4.2,
            "CONFIRMED_INDUSTRIAL_ANOMALY",
            "HIGH",
            "RULE_01_FACILITY_THERMAL_ANOMALY",
        ),
        # Rule 1b: Extreme thermal spike inside an existing persistent gas flare cluster
        (
            185.0,
            True,
            True,
            0.65,
            4.8,
            "CONFIRMED_INDUSTRIAL_ANOMALY",
            "HIGH",
            "RULE_01_FACILITY_THERMAL_ANOMALY",
        ),
        # Rule 2: Steady recurring industrial gas flare at normal baseline FRP
        (
            46.0,
            True,
            True,
            0.65,
            0.3,
            "ROUTINE_INDUSTRIAL_FLARE",
            "LOW",
            "RULE_02_ROUTINE_GAS_FLARE",
        ),
        # Rule 3: Low-persistence moderate FRP detection inside 500m proximity buffer
        (
            32.0,
            True,
            False,
            0.05,
            0.8,
            "BUFFER_ZONE_WATCH",
            "MEDIUM",
            "RULE_03_BUFFER_PROXIMITY_WATCH",
        ),
        # Rule 4: Outside all registered industrial zones and safety buffers
        (
            140.0,
            False,
            False,
            0.0,
            0.0,
            "NON_INDUSTRIAL_WILDFIRE_OR_NOISE",
            "INFO",
            "RULE_04_OUTSIDE_INDUSTRIAL_ZONE",
        ),
    ],
)
def test_classify_hotspot_decision_matrix(
    frp_mw: float,
    within_buffer: bool,
    is_inside: bool,
    persistence_ratio: float,
    frp_zscore: float,
    expected_verdict: str,
    expected_severity: str,
    expected_rule_id: str,
) -> None:
    """Verify all 4 deterministic verdicts and the persistent-flare spike boundary."""
    facility = _facility() if within_buffer else None
    spatial = SpatialContext(
        facility=facility,
        distance_to_facility_m=0.0 if is_inside else (210.0 if within_buffer else 8500.0),
        is_inside_polygon=is_inside,
        is_within_safety_buffer=within_buffer,
    )
    persistence = PersistenceMetrics(
        persistence_ratio=persistence_ratio,
        cluster_detection_count=10 if persistence_ratio >= 0.30 else 1,
        active_days_count=10 if persistence_ratio >= 0.30 else 1,
        lookback_days=21,
        frp_zscore=frp_zscore,
        baseline_median_frp_mw=45.0,
    )

    decision = classify_hotspot(_hotspot(frp_mw), spatial, persistence)

    assert decision.verdict == expected_verdict
    assert decision.severity == expected_severity
    assert decision.rule_id == expected_rule_id
    assert 0.0 < decision.confidence_score <= 1.0
    assert len(decision.rationale) > 15


def test_classifier_gates_low_confidence_sensor_artifacts() -> None:
    """Low-confidence (<30%) high-FRP glitch returns UNVERIFIED_LOW_CONFIDENCE."""
    fac = Facility(
        id="OSM-HYD-PATANCHERU",
        name="Patancheru IDA Chemical & Pharma Cluster",
        facility_type="chemical_plant",
        region="Hyderabad, Telangana",
        centroid_lat=17.5325,
        centroid_lon=78.2645,
        polygon_wkt=(
            "POLYGON((78.2580 17.5270, 78.2710 17.5270, "
            "78.2710 17.5380, 78.2580 17.5380, 78.2580 17.5270))"
        ),
        expected_flare_frp_mw=12.0,
    )
    noisy_target = ThermalHotspot(
        id="HS-GLINT",
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=180.0,
        brightness_k=380.0,
        confidence=15,
        satellite="VIIRS_SNPP",
        acquired_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
    )
    spatial = SpatialContext(
        facility=fac,
        distance_to_facility_m=0.0,
        is_inside_polygon=True,
        is_within_safety_buffer=True,
    )
    persistence = PersistenceMetrics(
        persistence_ratio=0.0,
        cluster_detection_count=1,
        active_days_count=1,
        lookback_days=21,
        frp_zscore=8.5,
        baseline_median_frp_mw=12.0,
    )
    decision = classify_hotspot(noisy_target, spatial, persistence, min_confidence=30)

    assert decision.verdict == "UNVERIFIED_LOW_CONFIDENCE"
    assert decision.rule_id == "RULE_00_LOW_CONFIDENCE_NOISE"
