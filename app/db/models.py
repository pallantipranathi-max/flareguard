"""
SQLAlchemy ORM models for FlareGuard (ThermoVerify AI — SIH26162).

Defines registered OpenStreetMap industrial facilities, NASA FIRMS thermal hotspots,
and deterministic verification audit records.
"""

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class Facility(Base, TimestampMixin):
    """Registered industrial facility polygon sourced from OpenStreetMap (OSM)."""

    __tablename__ = "facilities"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    facility_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(128), nullable=False)
    centroid_lat: Mapped[float] = mapped_column(Float, nullable=False)
    centroid_lon: Mapped[float] = mapped_column(Float, nullable=False)
    # Well-Known Text (WKT) polygon geometry parsed by Shapely in Stage 1
    polygon_wkt: Mapped[str] = mapped_column(Text, nullable=False)
    expected_flare_frp_mw: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)


class ThermalHotspot(Base, TimestampMixin):
    """Satellite thermal anomaly detection ingested from NASA FIRMS telemetry."""

    __tablename__ = "thermal_hotspots"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    longitude: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    # Fire Radiative Power (MW) and brightness temperature (Kelvin)
    frp_mw: Mapped[float] = mapped_column(Float, nullable=False)
    brightness_k: Mapped[float] = mapped_column(Float, nullable=False)
    # Sensor detection confidence percentage (0-100) and instrument identifier
    confidence: Mapped[int] = mapped_column(Integer, nullable=False)
    satellite: Mapped[str] = mapped_column(String(32), nullable=False, default="VIIRS_SNPP")
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    # Composite spatial-temporal index for fast 21-day rolling window queries
    __table_args__ = (
        Index("ix_hotspot_lat_lon_time", "latitude", "longitude", "acquired_at"),
    )
