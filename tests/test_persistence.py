"""
Unit tests for Stage 2 21-day DBSCAN persistence and MAD FRP Z-score (app/engine/persistence.py).
"""

from datetime import UTC, datetime, timedelta

from app.db.models import ThermalHotspot
from app.engine.persistence import evaluate_temporal_persistence

BASE_TIME = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)


def _make_hotspot(
    hid: str,
    lat: float,
    lon: float,
    frp_mw: float,
    days_ago: int,
) -> ThermalHotspot:
    """Build an in-memory ThermalHotspot instance offset by `days_ago` from BASE_TIME."""
    return ThermalHotspot(
        id=hid,
        latitude=lat,
        longitude=lon,
        frp_mw=frp_mw,
        brightness_k=330.0,
        confidence=85,
        satellite="VIIRS_SNPP",
        acquired_at=BASE_TIME - timedelta(days=days_ago),
    )


def test_steady_industrial_flare_high_persistence() -> None:
    """Verify continuous gas flaring yields high persistence and low anomaly Z-score."""
    baseline_frps = [45.0, 46.0, 47.0, 45.5, 48.0, 46.5, 45.0, 47.5, 46.0, 46.5]
    history = [
        _make_hotspot(f"H-{idx}", 22.3450, 69.8520, frp, days_ago=(idx + 1) * 2)
        for idx, frp in enumerate(baseline_frps)
    ]
    target = _make_hotspot("H-TARGET", 22.3450, 69.8520, frp_mw=46.5, days_ago=0)

    metrics = evaluate_temporal_persistence(target, history)

    assert metrics.persistence_ratio >= 0.45
    assert metrics.active_days_count == 11
    assert abs(metrics.frp_zscore) < 1.5


def test_sudden_explosion_spike_high_zscore() -> None:
    """Verify an extreme FRP surge inside a persistent flare cluster triggers a high Z-score."""
    baseline_frps = [45.0, 46.0, 47.0, 45.5, 48.0, 46.5, 45.0, 47.5, 46.0, 46.5]
    history = [
        _make_hotspot(f"H-{idx}", 22.3450, 69.8520, frp, days_ago=(idx + 1) * 2)
        for idx, frp in enumerate(baseline_frps)
    ]
    target = _make_hotspot("H-SPIKE", 22.3450, 69.8520, frp_mw=175.0, days_ago=0)

    metrics = evaluate_temporal_persistence(target, history)

    assert metrics.persistence_ratio >= 0.45
    assert metrics.frp_zscore > 3.5


def test_isolated_noise_hotspot_zero_persistence() -> None:
    """Verify an isolated non-recurring thermal spike returns zero persistence and high Z-score."""
    target = _make_hotspot("H-ISOLATED", 17.5325, 78.2645, frp_mw=150.0, days_ago=0)

    metrics = evaluate_temporal_persistence(
        target,
        historical_hotspots=[],
        facility_baseline_frp_mw=25.0,
    )

    assert metrics.persistence_ratio == 0.0
    assert metrics.cluster_detection_count == 1
    assert metrics.frp_zscore > 3.5


def test_zero_variance_baseline_fallback() -> None:
    """Verify identical historical FRP readings (MAD == 0) fall back without ZeroDivisionError."""
    history = [
        _make_hotspot(f"H-FLAT-{idx}", 24.1980, 82.6640, frp_mw=40.0, days_ago=idx + 1)
        for idx in range(5)
    ]
    target = _make_hotspot("H-FLAT-SPIKE", 24.1980, 82.6640, frp_mw=80.0, days_ago=0)

    metrics = evaluate_temporal_persistence(target, history)

    assert metrics.baseline_median_frp_mw == 40.0
    assert metrics.frp_zscore > 3.5
