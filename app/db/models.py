"""
SQLAlchemy ORM models for FlareGuard (ThermoVerify AI — SIH26162).

Defines registered OpenStreetMap industrial facilities, NASA FIRMS thermal hotspots,
and deterministic verification audit records.
"""

from sqlalchemy import Float, String, Text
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
