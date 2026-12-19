"""
API integration tests for FlareGuard operational endpoints (app/api/verification.py).
"""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.models import Facility
from app.db.session import get_db
from app.main import app


@pytest.fixture
def api_client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to an isolated in-memory SQLite database."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    seed_db: Session = TestingSessionLocal()
    seed_db.add(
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
        )
    )
    seed_db.commit()
    seed_db.close()

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)


def test_verify_single_hotspot_and_attach_sop_guidance(
    api_client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Verify POST /api/v1/verify flags Patancheru anomaly and attaches NDMA SOP citations."""
    res = api_client.post(
        "/api/v1/verify?include_sop=true",
        headers=auth_headers,
        json={
            "latitude": 17.5325,
            "longitude": 78.2645,
            "frp_mw": 168.0,
            "brightness_k": 366.0,
            "confidence": 91,
            "satellite": "VIIRS_SNPP",
            "acquired_at": datetime(2026, 12, 16, 12, 0, tzinfo=UTC).isoformat(),
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["facility_id"] == "OSM-HYD-PATANCHERU"
    assert body["classification"] == "CONFIRMED_INDUSTRIAL_ANOMALY"
    assert body["alert_suppressed"] is False
    assert body["sop_copilot"] is not None
    assert len(body["sop_copilot"]["citations"]) >= 1


def test_batch_verify_facilities_geojson_and_stats(
    api_client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Verify /verify/batch, /facilities GeoJSON, /hotspots, and /stats work together."""
    batch_res = api_client.post(
        "/api/v1/verify/batch",
        headers=auth_headers,
        json={
            "include_sop_for_anomalies": False,
            "hotspots": [
                {
                    "latitude": 17.5325,
                    "longitude": 78.2645,
                    "frp_mw": 175.0,
                    "brightness_k": 370.0,
                    "confidence": 94,
                    "satellite": "VIIRS_SNPP",
                    "acquired_at": "2026-12-16T12:10:00Z",
                },
                {
                    "latitude": 18.3200,
                    "longitude": 82.8700,
                    "frp_mw": 120.0,
                    "brightness_k": 350.0,
                    "confidence": 85,
                    "satellite": "VIIRS_NOAA20",
                    "acquired_at": "2026-12-16T12:15:00Z",
                },
            ],
        },
    )
    assert batch_res.status_code == 200
    batch_body = batch_res.json()
    assert batch_body["total_processed"] == 2
    assert batch_body["confirmed_anomalies"] == 1
    assert batch_body["suppressed_count"] == 1

    geojson_res = api_client.get("/api/v1/facilities", headers=auth_headers)
    assert geojson_res.status_code == 200
    geojson = geojson_res.json()
    assert geojson["type"] == "FeatureCollection"
    assert len(geojson["features"]) == 1
    assert geojson["features"][0]["id"] == "OSM-HYD-PATANCHERU"

    stats_res = api_client.get("/api/v1/stats", headers=auth_headers)
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total_events"] == 2
    assert stats["confirmed_anomalies"] == 1
    assert stats["suppressed_false_positives"] == 1
    assert stats["suppression_rate_pct"] == 50.0


def test_api_v1_routes_require_bearer_token(api_client: TestClient) -> None:
    """Verify protected /api/v1/* endpoints reject unauthenticated calls with 401."""
    assert api_client.get("/api/v1/stats").status_code == 401
    assert api_client.get("/api/v1/facilities").status_code == 401
    assert api_client.get("/api/v1/hotspots").status_code == 401
    assert (
        api_client.post("/api/v1/sop/query", json={"query": "Patancheru fire"}).status_code == 401
    )


def test_ingest_firms_csv_endpoint(api_client: TestClient, auth_headers: dict[str, str]) -> None:
    """Verify POST /api/v1/ingest/firms parses NASA FIRMS CSV and verifies detections."""
    csv_body = (
        "latitude,longitude,bright_ti4,acq_date,acq_time,satellite,confidence,frp\n"
        "17.5325,78.2645,368.5,2026-12-18,0830,N,h,172.0\n"
    )
    res = api_client.post(
        "/api/v1/ingest/firms",
        headers=auth_headers,
        json={"csv_text": csv_body, "include_sop_for_anomalies": False},
    )
    assert res.status_code == 200
    assert res.json()["confirmed_anomalies"] == 1
