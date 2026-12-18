"""
Pydantic v2 request and response schemas for NASA FIRMS telemetry and verification outputs.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ClassificationType(StrEnum):
    """Deterministic operational verification outcomes for thermal hotspots."""

    CONFIRMED_INDUSTRIAL_ANOMALY = "CONFIRMED_INDUSTRIAL_ANOMALY"
    ROUTINE_INDUSTRIAL_FLARE = "ROUTINE_INDUSTRIAL_FLARE"
    BUFFER_ZONE_WATCH = "BUFFER_ZONE_WATCH"
    NON_INDUSTRIAL_WILDFIRE_OR_NOISE = "NON_INDUSTRIAL_WILDFIRE_OR_NOISE"
    UNVERIFIED_LOW_CONFIDENCE = "UNVERIFIED_LOW_CONFIDENCE"


class HotspotIngestRequest(BaseModel):
    """Incoming satellite thermal hotspot detection payload validated at API boundary."""

    id: str | None = Field(default=None, max_length=64)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    frp_mw: float = Field(..., gt=0.0, description="Fire Radiative Power in Megawatts")
    brightness_k: float = Field(..., gt=200.0, lt=1500.0)
    confidence: int = Field(..., ge=0, le=100)
    satellite: str = Field(default="VIIRS_SNPP", max_length=32)
    acquired_at: datetime


class VerificationAuditResponse(BaseModel):
    """Complete deterministic audit trace returned for a verified thermal hotspot."""

    model_config = ConfigDict(from_attributes=True)

    hotspot_id: str
    classification: ClassificationType
    facility_id: str | None = None
    facility_name: str | None = None
    distance_to_facility_m: float | None = None
    is_within_safety_buffer: bool
    persistence_ratio: float
    frp_zscore: float
    alert_suppressed: bool
    rule_triggered: str
