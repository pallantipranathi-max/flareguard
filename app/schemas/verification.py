"""
Pydantic v2 request and response schemas for FlareGuard operational REST endpoints.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.rag import SOPQueryResponse
from app.schemas.telemetry import HotspotIngestRequest


class VerificationEventResponse(BaseModel):
    """Auditable verification result returned by POST /api/v1/verify and GET /api/v1/hotspots."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    hotspot_id: str
    facility_id: str | None
    classification: str
    distance_to_facility_m: float | None
    is_within_safety_buffer: bool
    persistence_ratio: float
    frp_zscore: float
    alert_suppressed: bool
    rule_triggered: str
    rationale: str | None = None
    sop_copilot: SOPQueryResponse | None = None
    created_at: datetime | None = None


class BatchVerifyRequest(BaseModel):
    """Batch telemetry ingestion payload for evaluating multiple hotspots in one request."""

    hotspots: list[HotspotIngestRequest] = Field(..., min_length=1, max_length=100)
    include_sop_for_anomalies: bool = False


class BatchVerifyResponse(BaseModel):
    """Summary and itemized results for batch hotspot verification."""

    total_processed: int
    confirmed_anomalies: int
    suppressed_count: int
    results: list[VerificationEventResponse]


class GeoJSONFeatureCollection(BaseModel):
    """RFC 7946 GeoJSON FeatureCollection representing registered industrial facility polygons."""

    type: str = "FeatureCollection"
    features: list[dict[str, Any]]


class SystemStatsResponse(BaseModel):
    """Operational telemetry & false-positive suppression KPIs."""

    facilities_monitored: int
    total_hotspots: int
    total_events: int
    confirmed_anomalies: int
    buffer_watches: int
    suppressed_false_positives: int
    suppression_rate_pct: float
