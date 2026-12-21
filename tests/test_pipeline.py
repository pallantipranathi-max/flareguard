"""
Integration tests for the end-to-end 3-stage verification pipeline (app/engine/pipeline.py).
"""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.models import Facility, ThermalHotspot, VerificationEvent
from app.engine.pipeline import _load_candidate_facilities, verify_and_persist_hotspot
from app.schemas.telemetry import HotspotIngestRequest


@pytest.fixture
def seeded_db() -> Generator[Session, None, None]:
    """Create an isolated in-memory SQLite database pre-loaded with Indian OSM facilities."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        db.add_all(
            [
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
                    id="OSM-JAMNAGAR-RIL",
                    name="Reliance Jamnagar Refinery Complex",
                    facility_type="petroleum_refinery",
                    region="Gujarat",
                    centroid_lat=22.3450,
                    centroid_lon=69.8520,
                    polygon_wkt=(
                        "POLYGON((69.8400 22.3400, 69.8600 22.3400, "
                        "69.8600 22.3500, 69.8400 22.3500, 69.8400 22.3400))"
                    ),
                    expected_flare_frp_mw=45.0,
                ),
            ]
        )
        db.commit()
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def test_pipeline_confirms_patancheru_industrial_anomaly(seeded_db: Session) -> None:
    """Verify sudden high-FRP detection inside Patancheru triggers an un-suppressed alert."""
    payload = HotspotIngestRequest(
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=172.0,
        brightness_k=368.5,
        confidence=92,
        satellite="VIIRS_SNPP",
        acquired_at=datetime(2026, 12, 16, 10, 0, tzinfo=UTC),
    )

    output = verify_and_persist_hotspot(seeded_db, payload)

    assert output.event.facility_id == "OSM-HYD-PATANCHERU"
    assert output.event.classification == "CONFIRMED_INDUSTRIAL_ANOMALY"
    assert output.event.alert_suppressed is False
    assert output.event.rule_triggered == "RULE_01_FACILITY_THERMAL_ANOMALY"


def test_pipeline_suppresses_araku_non_industrial_wildfire(seeded_db: Session) -> None:
    """Verify high-FRP forest fire far outside OSM industrial zones is suppressed."""
    payload = HotspotIngestRequest(
        latitude=18.3200,
        longitude=82.8700,
        frp_mw=145.0,
        brightness_k=355.0,
        confidence=88,
        satellite="VIIRS_NOAA20",
        acquired_at=datetime(2026, 12, 16, 10, 15, tzinfo=UTC),
    )

    output = verify_and_persist_hotspot(seeded_db, payload)

    assert output.event.facility_id is None
    assert output.event.classification == "NON_INDUSTRIAL_WILDFIRE_OR_NOISE"
    assert output.event.alert_suppressed is True
    assert output.event.rule_triggered == "RULE_04_OUTSIDE_INDUSTRIAL_ZONE"


def test_pipeline_ignores_colliding_client_hotspot_ids(seeded_db: Session) -> None:
    """Reusing a client-supplied ID for a distinct detection never raises IntegrityError."""
    first = verify_and_persist_hotspot(
        db=seeded_db,
        payload=HotspotIngestRequest(
            id="CLIENT-CUSTOM-001",
            latitude=17.5325,
            longitude=78.2645,
            frp_mw=165.0,
            brightness_k=365.0,
            confidence=90,
            satellite="VIIRS_SNPP",
            acquired_at="2026-12-18T10:00:00Z",
        ),
    )
    second = verify_and_persist_hotspot(
        db=seeded_db,
        payload=HotspotIngestRequest(
            id="CLIENT-CUSTOM-001",
            latitude=22.3620,
            longitude=69.8650,
            frp_mw=45.0,
            brightness_k=325.0,
            confidence=88,
            satellite="VIIRS_SNPP",
            acquired_at="2026-12-18T11:00:00Z",
        ),
    )
    assert first.hotspot.id != second.hotspot.id


def test_pipeline_deduplicates_rounded_coordinates_and_orphan_hotspots(seeded_db: Session) -> None:
    """Duplicate detections with 5-decimal rounding or missing events never insert extra rows."""
    ts = datetime(2026, 12, 19, 9, 30, tzinfo=UTC)
    first = verify_and_persist_hotspot(
        seeded_db,
        HotspotIngestRequest(
            latitude=17.532501,
            longitude=78.264501,
            frp_mw=170.0,
            brightness_k=365.0,
            confidence=91,
            satellite="VIIRS_SNPP",
            acquired_at=ts,
        ),
    )
    duplicate = verify_and_persist_hotspot(
        seeded_db,
        HotspotIngestRequest(
            latitude=17.532504,
            longitude=78.264504,
            frp_mw=170.0,
            brightness_k=365.0,
            confidence=91,
            satellite="VIIRS_SNPP",
            acquired_at=ts,
        ),
    )
    assert duplicate.hotspot.id == first.hotspot.id
    assert duplicate.event.id == first.event.id

    # Simulate an incomplete hotspot row without a verification event
    orphan_ts = datetime(2026, 12, 19, 10, 30, tzinfo=UTC)
    orphan = ThermalHotspot(
        id="HS-ORPHAN-01",
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=160.0,
        brightness_k=360.0,
        confidence=90,
        satellite="VIIRS_SNPP",
        acquired_at=orphan_ts,
    )
    seeded_db.add(orphan)
    seeded_db.commit()

    recovered = verify_and_persist_hotspot(
        seeded_db,
        HotspotIngestRequest(
            latitude=17.5325,
            longitude=78.2645,
            frp_mw=160.0,
            brightness_k=360.0,
            confidence=90,
            satellite="VIIRS_SNPP",
            acquired_at=orphan_ts,
        ),
    )
    assert recovered.hotspot.id == "HS-ORPHAN-01"
    total_matching = seeded_db.scalar(
        select(func.count(ThermalHotspot.id)).where(ThermalHotspot.acquired_at == orphan_ts)
    )
    assert total_matching == 1
    assert seeded_db.scalar(
        select(VerificationEvent).where(VerificationEvent.hotspot_id == "HS-ORPHAN-01")
    )


def test_load_candidate_facilities_filters_by_bounding_box(seeded_db: Session) -> None:
    """Only facilities within 0.50 deg of target coordinates are loaded ."""
    near_hyderabad = _load_candidate_facilities(seeded_db, latitude=17.5325, longitude=78.2645)
    assert [f.id for f in near_hyderabad] == ["OSM-HYD-PATANCHERU"]
