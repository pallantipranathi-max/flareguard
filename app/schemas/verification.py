"""
Pydantic v2 request and response schemas for FlareGuard operational REST endpoints.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class FirmsIngestRequest(BaseModel):
    """Request payload to ingest NASA FIRMS CSV text or fetch live Area API telemetry."""

    csv_text: str | None = Field(
        default=None,
        max_length=500_000,
        description="Optional raw NASA FIRMS CSV text; if omitted, fetches live Area API.",
    )
    bbox: str = Field(
        default="68.0,6.0,97.5,37.5",
        max_length=64,
        description="WGS84 bounding box (min_lon,min_lat,max_lon,max_lat) for live FIRMS fetch.",
    )
    days: int = Field(default=1, ge=1, le=5)
    include_sop_for_anomalies: bool = Field(default=False)

    @field_validator("bbox")
    @classmethod
    def validate_wgs84_bbox(cls, value: str) -> str:
        """Ensure bbox contains four comma-separated WGS84 coordinates with no whitespace"""
        if any(ch.isspace() for ch in value):
            raise ValueError("bbox must not contain whitespace: min_lon,min_lat,max_lon,max_lat")
        parts = value.split(",")
        if len(parts) != 4:
            raise ValueError(
                "bbox must be 4 comma-separated numbers: min_lon,min_lat,max_lon,max_lat"
            )
        try:
            min_lon, min_lat, max_lon, max_lat = (float(p) for p in parts)
        except ValueError as exc:
            raise ValueError("bbox coordinates must be valid numbers.") from exc
        if not (-180.0 <= min_lon < max_lon <= 180.0 and -90.0 <= min_lat < max_lat <= 90.0):
            raise ValueError("bbox coordinates out of WGS84 range or min >= max.")
        return f"{min_lon},{min_lat},{max_lon},{max_lat}"
