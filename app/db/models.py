"""
SQLAlchemy ORM models for FlareGuard (ThermoVerify AI — SIH26162).

Defines registered OpenStreetMap industrial facilities, NASA FIRMS thermal hotspots,
deterministic verification audit records, and persisted JWT revocation entries.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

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

    verification_events: Mapped[list["VerificationEvent"]] = relationship(back_populates="facility")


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
    acquired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    verification_event: Mapped["VerificationEvent | None"] = relationship(
        back_populates="hotspot", uselist=False
    )

    # Composite spatial-temporal index for fast 21-day rolling window queries
    __table_args__ = (Index("ix_hotspot_lat_lon_time", "latitude", "longitude", "acquired_at"),)


class VerificationEvent(Base, TimestampMixin):
    """Deterministic verification audit record for a specific thermal hotspot."""

    __tablename__ = "verification_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    hotspot_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("thermal_hotspots.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    facility_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("facilities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    classification: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    distance_to_facility_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_within_safety_buffer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    persistence_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    frp_zscore: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    alert_suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rule_triggered: Mapped[str] = mapped_column(String(128), nullable=False)

    hotspot: Mapped["ThermalHotspot"] = relationship(back_populates="verification_event")
    facility: Mapped["Facility | None"] = relationship(back_populates="verification_events")


class RevokedToken(Base, TimestampMixin):
    """Persisted JWT revocation record keyed by token JTI until natural expiration."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class LoginAttempt(Base):
    """Persisted failed login attempt record for multi-instance sliding-window rate limiting."""

    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_ip: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
