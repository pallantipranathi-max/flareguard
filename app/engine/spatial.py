"""
Stage 1: Spatial Context Attribution Engine (v2 — Planar Nearest-Point + WGS84 Distance).

Evaluates whether a satellite thermal hotspot falls inside, on the boundary of, or within
the safety buffer (meters) of any registered industrial facility polygon using planar
nearest-point projection followed by WGS84 ellipsoid geodesic distance measurement.
"""

from dataclasses import dataclass
from functools import lru_cache

from pyproj import Geod
from shapely import wkt
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from app.db.models import Facility

# WGS84 ellipsoid model for accurate geodesic distance calculations across latitudes
_WGS84_GEOD = Geod(ellps="WGS84")


@lru_cache(maxsize=256)
def parse_facility_geometry(polygon_wkt: str) -> BaseGeometry:
    """Parse and cache WKT polygon/multipolygon geometries across requests."""
    return wkt.loads(polygon_wkt)


@dataclass(frozen=True)
class SpatialContext:
    """Result of spatial attribution against registered industrial facility polygons."""

    facility: Facility | None
    distance_to_facility_m: float | None
    is_inside_polygon: bool
    is_within_safety_buffer: bool


def _geodesic_distance_meters(polygon: BaseGeometry, hotspot_point: Point) -> float:
    """Compute exact WGS84 geodesic distance in meters from polygon boundary to point."""
    nearest_poly_point = nearest_points(polygon, hotspot_point)[0]
    _, _, distance_m = _WGS84_GEOD.inv(
        nearest_poly_point.x,
        nearest_poly_point.y,
        hotspot_point.x,
        hotspot_point.y,
    )
    return float(distance_m)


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

    closest_facility: Facility | None = None
    min_distance_m = float("inf")

    for facility in facilities:
        polygon = parse_facility_geometry(facility.polygon_wkt)
        if polygon.covers(hotspot_point):
            return SpatialContext(
                facility=facility,
                distance_to_facility_m=0.0,
                is_inside_polygon=True,
                is_within_safety_buffer=True,
            )

        distance_m = _geodesic_distance_meters(polygon, hotspot_point)
        if distance_m < min_distance_m:
            min_distance_m = distance_m
            closest_facility = facility

    within_buffer = min_distance_m <= buffer_meters
    return SpatialContext(
        facility=closest_facility if within_buffer else None,
        distance_to_facility_m=round(min_distance_m, 2),
        is_inside_polygon=False,
        is_within_safety_buffer=within_buffer,
    )
