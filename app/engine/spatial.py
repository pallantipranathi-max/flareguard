"""
Stage 1: Spatial Context Attribution Engine (v1 — Shapely WKT Polygon & Degree Buffer).

Evaluates whether a satellite thermal hotspot falls inside or within the safety buffer
of any registered OpenStreetMap industrial facility polygon.
"""

from dataclasses import dataclass

from shapely import wkt
from shapely.geometry import Point

from app.db.models import Facility

# Approximate meters per degree at the equator (refined to PyProj geodesic in v2)
METERS_PER_DEGREE_APPROX = 111_320.0


@dataclass(frozen=True)
class SpatialContext:
    """Result of spatial attribution against registered industrial facility polygons."""

    facility: Facility | None
    distance_to_facility_m: float | None
    is_inside_polygon: bool
    is_within_safety_buffer: bool


def evaluate_spatial_context(
    latitude: float,
    longitude: float,
    facilities: list[Facility],
    buffer_meters: float = 500.0,
) -> SpatialContext:
    """Attribute a (latitude, longitude) point to the nearest matching facility polygon."""
    if not facilities:
        return SpatialContext(
            facility=None,
            distance_to_facility_m=None,
            is_inside_polygon=False,
            is_within_safety_buffer=False,
        )

    # Shapely uses (x=longitude, y=latitude) coordinate order
    hotspot_point = Point(longitude, latitude)
    buffer_deg = buffer_meters / METERS_PER_DEGREE_APPROX

    closest_facility: Facility | None = None
    min_distance_m = float("inf")
    inside_match = False

    for facility in facilities:
        polygon = wkt.loads(facility.polygon_wkt)
        if polygon.contains(hotspot_point):
            return SpatialContext(
                facility=facility,
                distance_to_facility_m=0.0,
                is_inside_polygon=True,
                is_within_safety_buffer=True,
            )

        distance_m = polygon.distance(hotspot_point) * METERS_PER_DEGREE_APPROX
        if distance_m < min_distance_m:
            min_distance_m = distance_m
            closest_facility = facility
            inside_match = polygon.buffer(buffer_deg).contains(hotspot_point)

    within_buffer = inside_match or (min_distance_m <= buffer_meters)
    return SpatialContext(
        facility=closest_facility if within_buffer else None,
        distance_to_facility_m=round(min_distance_m, 2),
        is_inside_polygon=False,
        is_within_safety_buffer=within_buffer,
    )
