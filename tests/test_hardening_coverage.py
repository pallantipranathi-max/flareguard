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
