"""
Unit tests for SQLAlchemy ORM relationships and idempotent database seeding.
"""

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import VerificationEvent
from data.seed import DATA_DIR, seed_facilities, seed_hotspots


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Provide an isolated in-memory SQLite database session per test."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = Session(bind=engine)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def test_seed_is_idempotent(db_session: Session) -> None:
    """Verify seeding inserts initial records once and skips duplicates on re-runs."""
    fac_first = seed_facilities(db_session, DATA_DIR / "osm_facilities.json")
    hot_first = seed_hotspots(db_session, DATA_DIR / "firms_sample.csv")
    db_session.commit()
    assert (fac_first, hot_first) == (12, 12)

    fac_second = seed_facilities(db_session, DATA_DIR / "osm_facilities.json")
    hot_second = seed_hotspots(db_session, DATA_DIR / "firms_sample.csv")
    db_session.commit()
    assert (fac_second, hot_second) == (0, 0)


def test_verification_event_relationships(db_session: Session) -> None:
    """Verify bidirectional ORM joins from VerificationEvent to Facility and ThermalHotspot."""
    seed_facilities(db_session, DATA_DIR / "osm_facilities.json")
    seed_hotspots(db_session, DATA_DIR / "firms_sample.csv")
    db_session.commit()

    event = VerificationEvent(
        id="VER-TEST-01",
        facility_id="OSM-HYD-PATANCHERU",
        hotspot_id="FIRMS-HYD-SPIKE-01",
        classification="CRITICAL_INDUSTRIAL_FIRE",
        is_within_safety_buffer=True,
        rule_triggered="RULE_1_SPIKE_IN_FACILITY",
    )
    db_session.add(event)
    db_session.commit()

    saved = db_session.get(VerificationEvent, "VER-TEST-01")
    assert saved is not None
    assert saved.facility is not None
    assert saved.facility.name == "Patancheru IDA Chemical & Pharma Cluster"
    assert saved.hotspot.frp_mw == 168.5
