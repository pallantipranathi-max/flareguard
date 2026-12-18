"""
Stage 2: Temporal Persistence & Thermal Anomaly Engine (v2 — 21-Day DBSCAN + MAD Z-Score).

Combines rolling 21-day Haversine DBSCAN clustering (single-linkage) with Median Absolute
Deviation (MAD) Modified Z-Score anomaly detection so FlareGuard catches sudden thermal
spikes even inside facilities with steady background gas flaring.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
from sklearn.cluster import DBSCAN

from app.db.models import ThermalHotspot

EARTH_RADIUS_KM = 6371.0088
MAD_CONSISTENCY_CONSTANT = 0.6745


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes from SQLite to timezone-aware UTC for safe comparison."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _compute_mad_zscore(
    target_frp: float, historical_frps: list[float]
) -> tuple[float, float | None]:
    """Compute outlier-resistant Modified Z-Score using Median Absolute Deviation (MAD)."""
    if not historical_frps:
        return 0.0, None

    values = np.asarray(historical_frps, dtype=float)
    baseline_median = float(np.median(values))
    mad = float(np.median(np.abs(values - baseline_median)))

    if mad > 0.0:
        z_score = MAD_CONSISTENCY_CONSTANT * (target_frp - baseline_median) / mad
    else:
        # Zero-variance baseline fallback (e.g., identical historical flare readings)
        fallback_scale = max(baseline_median * 0.10, 1.0)
        z_score = (target_frp - baseline_median) / fallback_scale

    return round(float(z_score), 3), round(baseline_median, 2)


@dataclass(frozen=True)
class PersistenceMetrics:
    """Temporal persistence and thermal anomaly summary for a target hotspot."""

    persistence_ratio: float
    cluster_detection_count: int
    active_days_count: int
    lookback_days: int
    frp_zscore: float
    baseline_median_frp_mw: float | None


def evaluate_temporal_persistence(
    target: ThermalHotspot,
    historical_hotspots: list[ThermalHotspot],
    lookback_days: int = 21,
    eps_km: float = 1.5,
    min_samples: int = 2,
    facility_baseline_frp_mw: float | None = None,
    min_confidence: int = 30,
    exclude_ids: frozenset[str] = frozenset(),
) -> PersistenceMetrics:
    """Compute 21-day DBSCAN persistence and MAD FRP Z-score for a target hotspot."""
    target_time = _ensure_utc(target.acquired_at)
    window_start = target_time - timedelta(days=lookback_days)

    # Filter out low-confidence sensor noise (<30%) and prior confirmed anomaly spikes
    window_hotspots = [
        hotspot
        for hotspot in historical_hotspots
        if hotspot.id != target.id
        and hotspot.id not in exclude_ids
        and hotspot.confidence >= min_confidence
        and window_start <= _ensure_utc(hotspot.acquired_at) <= target_time
    ]

    candidates = [target, *window_hotspots]
    coords_rad = np.radians([[h.latitude, h.longitude] for h in candidates])

    eps_rad = eps_km / EARTH_RADIUS_KM
    labels = DBSCAN(eps=eps_rad, min_samples=min_samples, metric="haversine").fit_predict(
        coords_rad
    )

    target_label = int(labels[0])
    if target_label == -1:
        fallback_history = (
            [facility_baseline_frp_mw] if facility_baseline_frp_mw is not None else []
        )
        z_score, baseline_median = _compute_mad_zscore(target.frp_mw, fallback_history)
        return PersistenceMetrics(
            persistence_ratio=0.0,
            cluster_detection_count=1,
            active_days_count=1,
            lookback_days=lookback_days,
            frp_zscore=z_score,
            baseline_median_frp_mw=baseline_median,
        )

    cluster_hotspots = [
        hotspot
        for hotspot, label in zip(candidates, labels, strict=True)
        if int(label) == target_label
    ]
    active_days = len({_ensure_utc(h.acquired_at).date() for h in cluster_hotspots})
    persistence_ratio = round(min(1.0, active_days / max(1, lookback_days)), 4)

    historical_cluster_frps = [h.frp_mw for h in cluster_hotspots if h.id != target.id]
    if not historical_cluster_frps and facility_baseline_frp_mw is not None:
        historical_cluster_frps = [facility_baseline_frp_mw]

    z_score, baseline_median = _compute_mad_zscore(target.frp_mw, historical_cluster_frps)

    return PersistenceMetrics(
        persistence_ratio=persistence_ratio,
        cluster_detection_count=len(cluster_hotspots),
        active_days_count=active_days,
        lookback_days=lookback_days,
        frp_zscore=z_score,
        baseline_median_frp_mw=baseline_median,
    )
