"""
Unit tests for Stage 1 WGS84 geodesic spatial context attribution (app/engine/spatial.py).
"""

import pytest

from app.db.models import Facility
from app.engine.spatial import evaluate_spatial_context


@pytest.fixture
def sample_facilities() -> list[Facility]:
    """Provide curated Indian industrial facility polygons for spatial attribution tests."""
    return [
        Facility(
            id="OSM-HYD-PATANCHERU",
            name="Patancheru IDA Chemical & Pharma Cluster",
            facility_type="chemical_industrial_zone",
            region="Telangana",
            centroid_lat=17.5325,
            centroid_lon=78.2645,
            polygon_wkt=(
                "POLYGON((78.2580 17.5270, 78.2710 17.5270, "
                "78.2710 17.5380, 78.2580 17.5380, 78.2580 17.5270))"
            ),
            expected_flare_frp_mw=25.0,
        ),
        Facility(
            id="OSM-VIZAG-HPCL",
            name="HPCL Visakhapatnam Refinery",
            facility_type="petroleum_refinery",
            region="Andhra Pradesh",
            centroid_lat=17.6885,
            centroid_lon=83.2465,
            polygon_wkt=(
                "POLYGON((83.2380 17.6810, 83.2550 17.6810, "
                "83.2550 17.6960, 83.2380 17.6960, 83.2380 17.6810))"
            ),
            expected_flare_frp_mw=45.0,
        ),
    ]


@pytest.mark.parametrize(
    ("latitude", "longitude", "expected_facility_id", "expected_inside", "expected_within_buffer"),
    [
        (17.5325, 78.2645, "OSM-HYD-PATANCHERU", True, True),  # Inside Patancheru polygon
        (17.5398, 78.2645, "OSM-HYD-PATANCHERU", False, True),  # ~200m north (within 500m buffer)
        (17.6885, 83.2465, "OSM-VIZAG-HPCL", True, True),  # Inside Vizag HPCL polygon
        (18.3200, 82.8700, None, False, False),  # Outside all industrial zones
    ],
)
def test_spatial_attribution_cases(
    sample_facilities: list[Facility],
    latitude: float,
    longitude: float,
    expected_facility_id: str | None,
    expected_inside: bool,
    expected_within_buffer: bool,
) -> None:
    """Verify inside-polygon, 500m geodesic buffer, and outside-zone attribution."""
    result = evaluate_spatial_context(latitude, longitude, sample_facilities)

    assert result.is_inside_polygon is expected_inside
    assert result.is_within_safety_buffer is expected_within_buffer
    assert result.distance_to_facility_m is not None

    if expected_facility_id is None:
        assert result.facility is None
        assert result.distance_to_facility_m > 500.0
    else:
        assert result.facility is not None
        assert result.facility.id == expected_facility_id
        if expected_inside:
            assert result.distance_to_facility_m == 0.0
        else:
            assert 0.0 < result.distance_to_facility_m <= 500.0


def test_multipolygon_facility_support() -> None:
    """Verify MultiPolygon WKT facilities match hotspots in non-primary sub-polygons."""
    multi_facility = Facility(
        id="OSM-MULTI-TEST",
        name="Split Petrochemical Complex",
        facility_type="petrochemical",
        region="Telangana",
        centroid_lat=17.45,
        centroid_lon=78.15,
        polygon_wkt=(
            "MULTIPOLYGON("
            "((78.10 17.40, 78.11 17.40, 78.11 17.41, 78.10 17.41, 78.10 17.40)), "
            "((78.20 17.50, 78.21 17.50, 78.21 17.51, 78.20 17.51, 78.20 17.50))"
            ")"
        ),
        expected_flare_frp_mw=30.0,
    )

    result = evaluate_spatial_context(17.505, 78.205, [multi_facility])
    assert result.facility is not None
    assert result.facility.id == "OSM-MULTI-TEST"
    assert result.is_inside_polygon is True
    assert result.is_within_safety_buffer is True
    assert result.distance_to_facility_m == 0.0


def test_spatial_covers_exact_polygon_boundary_edge() -> None:
    """Hotspot falling directly on a polygon edge attributes with 0.0m distance."""
    fac = Facility(
        id="OSM-HYD-PATANCHERU",
        name="Patancheru IDA Chemical & Pharma Cluster",
        facility_type="chemical_plant",
        region="Hyderabad, Telangana",
        centroid_lat=17.5325,
        centroid_lon=78.2645,
        polygon_wkt=(
            "POLYGON((78.2580 17.5270, 78.2710 17.5270, "
            "78.2710 17.5380, 78.2580 17.5380, 78.2580 17.5270))"
        ),
        expected_flare_frp_mw=12.0,
    )
    ctx = evaluate_spatial_context(latitude=17.5270, longitude=78.2645, facilities=[fac])
    assert ctx.facility is not None
    assert ctx.facility.id == "OSM-HYD-PATANCHERU"
    assert ctx.is_inside_polygon is True
    assert ctx.distance_to_facility_m == 0.0
