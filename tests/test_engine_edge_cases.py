"""
Regression unit tests for Stage 1-3 engine edge cases (spatial boundary, noise, spikes).
"""

from datetime import UTC, datetime, timedelta

from app.db.models import Facility, ThermalHotspot
from app.engine.classifier import classify_hotspot
from app.engine.persistence import evaluate_temporal_persistence
from app.engine.spatial import evaluate_spatial_context


def _sample_facility() -> Facility:
    return Facility(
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


def test_spatial_covers_exact_polygon_boundary_edge() -> None:
    """Hotspot falling directly on a polygon edge must attribute with 0.0m distance."""
    fac = _sample_facility()
    # Exact southern edge coordinate (lon=78.2645, lat=17.5270)
    ctx = evaluate_spatial_context(latitude=17.5270, longitude=78.2645, facilities=[fac])
    assert ctx.facility is not None
    assert ctx.facility.id == "OSM-HYD-PATANCHERU"
    assert ctx.is_inside_polygon is True
    assert ctx.distance_to_facility_m == 0.0


def test_persistence_filters_low_confidence_nocturnal_noise() -> None:
    """Detections below 30% confidence must be excluded from 21-day DBSCAN clustering."""
    base_time = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    target = ThermalHotspot(
        id="HS-TARGET",
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=15.0,
        brightness_k=320.0,
        confidence=85,
        satellite="VIIRS_SNPP",
        acquired_at=base_time,
    )
    noisy_history = [
        ThermalHotspot(
            id=f"HS-NOISE-{day}",
            latitude=17.5325,
            longitude=78.2645,
            frp_mw=14.0,
            brightness_k=315.0,
            confidence=18,  # Below 30% noise floor
            satellite="VIIRS_SNPP",
            acquired_at=base_time - timedelta(days=day),
        )
        for day in range(1, 12)
    ]

    metrics = evaluate_temporal_persistence(
        target=target,
        historical_hotspots=noisy_history,
        facility_baseline_frp_mw=12.0,
        min_confidence=30,
    )
    assert metrics.persistence_ratio == 0.0
    assert metrics.cluster_detection_count == 1


def test_persistence_excludes_prior_confirmed_anomalies_from_baseline() -> None:
    """Prior confirmed anomaly spikes must not inflate the normal flare baseline median."""
    base_time = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    target = ThermalHotspot(
        id="HS-SPIKE-2",
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=172.0,
        brightness_k=370.0,
        confidence=94,
        satellite="VIIRS_SNPP",
        acquired_at=base_time,
    )
    routine_history = [
        ThermalHotspot(
            id=f"HS-FLARE-{day}",
            latitude=17.5325,
            longitude=78.2645,
            frp_mw=12.0 + (day % 2),
            brightness_k=310.0,
            confidence=85,
            satellite="VIIRS_SNPP",
            acquired_at=base_time - timedelta(days=day + 2),
        )
        for day in range(1, 5)
    ]
    prior_spike = ThermalHotspot(
        id="HS-SPIKE-1",
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=170.0,
        brightness_k=368.0,
        confidence=92,
        satellite="VIIRS_SNPP",
        acquired_at=base_time - timedelta(hours=2),
    )

    metrics = evaluate_temporal_persistence(
        target=target,
        historical_hotspots=[*routine_history, prior_spike],
        exclude_ids=frozenset({"HS-SPIKE-1"}),
    )
    assert metrics.baseline_median_frp_mw is not None
    assert metrics.baseline_median_frp_mw <= 13.0
    assert metrics.frp_zscore > 50.0


def test_classifier_gates_low_confidence_sensor_artifacts() -> None:
    """Low-confidence (<30%) high-FRP glitch must return UNVERIFIED_LOW_CONFIDENCE."""
    fac = _sample_facility()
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
    spatial = evaluate_spatial_context(17.5325, 78.2645, [fac])
    persistence = evaluate_temporal_persistence(noisy_target, [], facility_baseline_frp_mw=12.0)
    decision = classify_hotspot(noisy_target, spatial, persistence, min_confidence=30)

    assert decision.verdict == "UNVERIFIED_LOW_CONFIDENCE"
    assert decision.rule_id == "RULE_00_LOW_CONFIDENCE_NOISE"
