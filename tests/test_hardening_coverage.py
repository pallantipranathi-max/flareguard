"""
Targeted security and regression tests for payload limits, bounding-box validation,
LRU cache eviction, and database session lifecycle.
"""

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import MAX_REQUEST_BODY_BYTES, app
from app.schemas.verification import FirmsIngestRequest
from app.services import firms_client

client = TestClient(app)


def test_bbox_validator_rejects_whitespace_and_invalid_ranges() -> None:
    """Ensure bbox rejects spaces and out-of-range WGS84 values."""
    with pytest.raises(ValidationError):
        FirmsIngestRequest(bbox="68.0, 6.0, 97.5, 37.5")

    with pytest.raises(ValidationError):
        FirmsIngestRequest(bbox="97.5,6.0,68.0,37.5")

    valid = FirmsIngestRequest(bbox="68.0,6.0,97.5,37.5")
    assert valid.bbox == "68.0,6.0,97.5,37.5"


def test_chunked_streaming_payload_over_1mib_returns_413() -> None:
    """Chunked requests without Content-Length exceeding 1 MiB must return HTTP 413."""
    token = create_access_token("ndma_officer")

    def _chunk_generator() -> Iterator[bytes]:
        chunk = b"x" * 262_144
        for _ in range(5):
            yield chunk

    res = client.post(
        "/api/v1/verify",
        content=_chunk_generator(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    assert res.status_code == 413


@pytest.mark.anyio
async def test_firms_cache_evicts_oldest_entries_beyond_max_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FIRMS live cache enforces bounded LRU eviction at FIRMS_CACHE_MAX_ENTRIES."""
    firms_client._firms_live_cache.clear()
    monkeypatch.setattr(firms_client, "FIRMS_CACHE_MAX_ENTRIES", 2)

    sample_csv = (
        "latitude,longitude,bright_ti4,acq_date,acq_time,satellite,confidence,frp\n"
        "17.5325,78.2645,365.0,2026-12-16,1000,VIIRS_SNPP,h,172.0\n"
    )

    class _DummyResponse:
        text = sample_csv

        def raise_for_status(self) -> None:
            return None

    class _DummyClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self) -> "_DummyClient":
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def get(self, url: str) -> _DummyResponse:
            return _DummyResponse()

    monkeypatch.setattr(httpx, "AsyncClient", _DummyClient)
    cfg = Settings(NASA_FIRMS_MAP_KEY="test_firms_key")

    await firms_client.fetch_live_firms_hotspots(bbox="68.0,6.0,70.0,8.0", days=1, settings=cfg)
    await firms_client.fetch_live_firms_hotspots(bbox="70.0,6.0,72.0,8.0", days=1, settings=cfg)
    await firms_client.fetch_live_firms_hotspots(bbox="72.0,6.0,74.0,8.0", days=1, settings=cfg)

    assert len(firms_client._firms_live_cache) == 2
    keys = list(firms_client._firms_live_cache.keys())
    assert keys[0][1] == "70.0,6.0,72.0,8.0"
    assert keys[1][1] == "72.0,6.0,74.0,8.0"
    firms_client._firms_live_cache.clear()


def test_session_factory_and_hotspots_list_endpoint() -> None:
    """Exercise get_db generator and GET /api/v1/hotspots listing endpoint."""
    gen = get_db()
    session = next(gen)
    assert session is not None
    with pytest.raises(StopIteration):
        next(gen)

    token = create_access_token("ndma_officer")
    res = client.get(
        "/api/v1/hotspots?limit=5",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert isinstance(res.json(), list)
    assert MAX_REQUEST_BODY_BYTES == 1_048_576


def test_logout_revokes_token_immediately() -> None:
    """Verify POST /auth/logout revokes the caller's token so subsequent calls return 401."""
    token = create_access_token("ndma_officer")
    headers = {"Authorization": f"Bearer {token}"}

    me_before = client.get("/auth/me", headers=headers)
    assert me_before.status_code == 200

    logout_res = client.post("/auth/logout", headers=headers)
    assert logout_res.status_code == 200
    assert logout_res.json()["status"] == "revoked"

    me_after = client.get("/auth/me", headers=headers)
    assert me_after.status_code == 401
    assert "revoked" in me_after.json()["detail"].lower()


def test_runtime_metrics_endpoint_returns_http_counters() -> None:
    """Verify GET /metrics requires auth and returns accumulated HTTP request counters."""
    unauth = client.get("/metrics")
    assert unauth.status_code == 401

    token = create_access_token("ndma_officer")
    res = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    body = res.json()
    assert "counters" in body
    assert body["counters"]["http_requests_total"] >= 1


def test_revoked_token_persists_across_in_memory_cache_clear() -> None:
    """Verify logged-out JWT JTIs remain revoked via SQLite even after memory cache clears."""
    from app.core import security
    from app.db.base import Base
    from app.db.session import engine

    Base.metadata.create_all(bind=engine)
    token = create_access_token("ndma_officer")
    headers = {"Authorization": f"Bearer {token}"}

    logout_res = client.post("/auth/logout", headers=headers)
    assert logout_res.status_code == 200

    # Simulate process restart by clearing the in-memory dictionary only
    security._revoked_jtis.clear()

    me_after_restart = client.get("/auth/me", headers=headers)
    assert me_after_restart.status_code == 401
    assert "revoked" in me_after_restart.json()["detail"].lower()


def test_retention_purge_dry_run_and_delete() -> None:
    """Verify data.retention purges expired hotspots/events while respecting --dry-run."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import create_engine, func, select
    from sqlalchemy.orm import sessionmaker

    from app.db.base import Base
    from app.db.models import ThermalHotspot, VerificationEvent
    from data.retention import purge_expired_records

    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SessionTest = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=eng)

    now = datetime.now(UTC)
    with SessionTest() as db:
        old_hs = ThermalHotspot(
            id="HS-OLD-001",
            latitude=17.53,
            longitude=78.26,
            frp_mw=50.0,
            brightness_k=330.0,
            confidence=85,
            satellite="VIIRS_SNPP",
            acquired_at=now - timedelta(days=120),
        )
        fresh_hs = ThermalHotspot(
            id="HS-NEW-001",
            latitude=17.53,
            longitude=78.26,
            frp_mw=50.0,
            brightness_k=330.0,
            confidence=85,
            satellite="VIIRS_SNPP",
            acquired_at=now - timedelta(days=5),
        )
        db.add_all([old_hs, fresh_hs])
        db.flush()
        db.add_all(
            [
                VerificationEvent(
                    id="EVT-OLD-001",
                    hotspot_id="HS-OLD-001",
                    facility_id=None,
                    classification="NON_INDUSTRIAL_WILDFIRE_OR_NOISE",
                    distance_to_facility_m=None,
                    is_within_safety_buffer=False,
                    persistence_ratio=0.0,
                    frp_zscore=0.0,
                    alert_suppressed=True,
                    rule_triggered="RULE_04_OUTSIDE_INDUSTRIAL_ZONE",
                ),
                VerificationEvent(
                    id="EVT-NEW-001",
                    hotspot_id="HS-NEW-001",
                    facility_id=None,
                    classification="NON_INDUSTRIAL_WILDFIRE_OR_NOISE",
                    distance_to_facility_m=None,
                    is_within_safety_buffer=False,
                    persistence_ratio=0.0,
                    frp_zscore=0.0,
                    alert_suppressed=True,
                    rule_triggered="RULE_04_OUTSIDE_INDUSTRIAL_ZONE",
                ),
            ]
        )
        db.commit()

        dry_summary = purge_expired_records(db=db, retention_days=90, dry_run=True)
        assert dry_summary["hotspots_matched"] == 1
        assert dry_summary["events_matched"] == 1
        assert db.scalar(select(func.count(ThermalHotspot.id))) == 2

        live_summary = purge_expired_records(db=db, retention_days=90, dry_run=False)
        assert live_summary["hotspots_matched"] == 1
        assert db.scalar(select(func.count(ThermalHotspot.id))) == 1
        assert db.scalar(select(func.count(VerificationEvent.id))) == 1


def test_expired_revoked_token_cleanup_and_logout_without_header() -> None:
    """Verify expired JTI entries are pruned automatically and /auth/logout requires a token."""
    from app.core.security import is_token_revoked, revoke_token_jti

    no_auth = client.post("/auth/logout")
    assert no_auth.status_code == 401

    revoke_token_jti("expired-jti-001", exp_timestamp=1.0)
    assert is_token_revoked("expired-jti-001") is False


def test_retention_purge_rejects_non_positive_days() -> None:
    """Verify purge_expired_records raises ValueError when retention_days < 1."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from data.retention import purge_expired_records

    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SessionTest = sessionmaker(bind=eng)
    with SessionTest() as db, pytest.raises(ValueError):
        purge_expired_records(db=db, retention_days=0, dry_run=True)


def test_login_rate_limiter_persists_in_database() -> None:
    """Verify failed login attempts are stored in SQLite and enforce 429 across requests."""
    from app.api.auth import LOGIN_RATE_LIMIT_MAX_ATTEMPTS, reset_login_rate_limiter
    from app.core.config import Settings, get_settings
    from app.db.base import Base
    from app.db.session import engine

    Base.metadata.create_all(bind=engine)
    reset_login_rate_limiter()

    app.dependency_overrides[get_settings] = lambda: Settings(
        OPERATOR_USERNAME="ndma_officer",
        OPERATOR_PASSWORD_HASH="$2b$12$invalidhashplaceholderforratelimittesting00000000000000",
    )
    try:
        for _ in range(LOGIN_RATE_LIMIT_MAX_ATTEMPTS):
            res = client.post(
                "/auth/token",
                json={"username": "ndma_officer", "password": "wrongpassword123"},
            )
            assert res.status_code == 401

        blocked = client.post(
            "/auth/token",
            json={"username": "ndma_officer", "password": "wrongpassword123"},
        )
        assert blocked.status_code == 429
    finally:
        app.dependency_overrides.clear()
        reset_login_rate_limiter()
