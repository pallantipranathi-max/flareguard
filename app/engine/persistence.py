"""
Stage 2: Temporal Persistence & Cluster Analysis Engine (v1 — 21-Day DBSCAN Haversine).

Groups satellite thermal detections over a rolling 21-day lookback window using density-based
spatial clustering (DBSCAN with Haversine distance) to separate recurring industrial flares
from sudden, non-recurring thermal anomalies.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
from sklearn.cluster import DBSCAN

from app.db.models import ThermalHotspot

EARTH_RADIUS_KM = 6371.0088


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes from SQLite to timezone-aware UTC for safe comparison."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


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
) -> PersistenceMetrics:
    """Compute 21-day DBSCAN spatial-temporal persistence metrics for a target hotspot."""
    target_time = _ensure_utc(target.acquired_at)
    window_start = target_time - timedelta(days=lookback_days)

    window_hotspots = [
        hotspot
        for hotspot in historical_hotspots
        if hotspot.id != target.id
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
        # Isolated thermal detection (noise point with no recurring cluster in lookback window)
        return PersistenceMetrics(
            persistence_ratio=0.0,
            cluster_detection_count=1,
            active_days_count=1,
            lookback_days=lookback_days,
            frp_zscore=0.0,
            baseline_median_frp_mw=None,
        )

    cluster_hotspots = [
        hotspot
        for hotspot, label in zip(candidates, labels, strict=True)
        if int(label) == target_label
    ]
    active_days = len({_ensure_utc(h.acquired_at).date() for h in cluster_hotspots})
    persistence_ratio = round(min(1.0, active_days / max(1, lookback_days)), 4)

    return PersistenceMetrics(
        persistence_ratio=persistence_ratio,
        cluster_detection_count=len(cluster_hotspots),
        active_days_count=active_days,
        lookback_days=lookback_days,
        frp_zscore=0.0,
        baseline_median_frp_mw=None,
    )
