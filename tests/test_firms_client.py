"""
Unit tests for NASA FIRMS CSV parser and async Area API client (app/services/firms_client.py).
"""

import asyncio
from unittest.mock import MagicMock

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import InvalidTelemetryError
from app.services.firms_client import fetch_live_firms_hotspots, parse_firms_csv


def test_parse_firms_csv_valid_rows() -> None:
    """Verify NASA FIRMS CSV rows normalize numeric and categorical confidence flags."""
    csv_text = (
        "latitude,longitude,frp,bright_ti4,confidence,satellite,acq_date,acq_time\n"
        "17.5325,78.2645,168.5,365.2,88,VIIRS_SNPP,2026-12-14,0830\n"
        "17.6885,83.2465,42.0,328.4,nominal,VIIRS_SNPP,2026-12-14,0915\n"
    )

    hotspots = parse_firms_csv(csv_text)

    assert len(hotspots) == 2
    assert hotspots[0].latitude == 17.5325
    assert hotspots[0].longitude == 78.2645
    assert hotspots[0].frp_mw == 168.5
    assert hotspots[0].brightness_k == 365.2
    assert hotspots[0].confidence == 88
    assert hotspots[1].confidence == 55


@pytest.mark.parametrize(
    "bad_csv",
    [
        "latitude,longitude,frp,bright_ti4,confidence,acq_date,acq_time\n999.0,78.26,25.0,320.0,80,2026-12-14,0830\n",
        "latitude,longitude,frp,bright_ti4,confidence,acq_date,acq_time\n17.53,78.26,not_a_float,320.0,80,2026-12-14,0830\n",
        "latitude,longitude,confidence\n17.53,78.26,80\n",
    ],
)
def test_parse_firms_csv_invalid_rows_raise(bad_csv: str) -> None:
    """Verify malformed coordinates, numeric types, or missing columns raise an error."""
    with pytest.raises(InvalidTelemetryError):
        parse_firms_csv(bad_csv)


def test_fetch_live_firms_hotspots_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify fetch_live_firms_hotspots parses mocked httpx responses without network calls."""
    sample_csv = (
        "latitude,longitude,frp,bright_ti4,confidence,satellite,acq_date,acq_time\n"
        "22.3450,69.8520,145.0,358.0,high,VIIRS_SNPP,2026-12-14,1045\n"
    )

    mock_response = MagicMock()
    mock_response.text = sample_csv
    mock_response.raise_for_status = MagicMock()

    class MockAsyncClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> "MockAsyncClient":
            return self

        async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
            pass

        async def get(self, url: str) -> MagicMock:
            assert "test-firms-key" in url
            return mock_response

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    cfg = Settings(NASA_FIRMS_MAP_KEY="test-firms-key")
    hotspots = asyncio.run(fetch_live_firms_hotspots(settings=cfg))

    assert len(hotspots) == 1
    assert hotspots[0].latitude == 22.3450
    assert hotspots[0].frp_mw == 145.0
    assert hotspots[0].confidence == 90


@pytest.mark.anyio
async def test_fetch_live_firms_hotspots_redacts_api_key_on_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify HTTP failures redact NASA_FIRMS_MAP_KEY from raised error messages."""
    import httpx

    from app.core.config import Settings
    from app.core.exceptions import InvalidTelemetryError
    from app.services.firms_client import fetch_live_firms_hotspots

    def _fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, request=request)

    transport = httpx.MockTransport(_fail_handler)
    orig_client = httpx.AsyncClient

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_client)
    cfg = Settings(NASA_FIRMS_MAP_KEY="secret_firms_key_98765")

    with pytest.raises(InvalidTelemetryError) as exc_info:
        await fetch_live_firms_hotspots(settings=cfg)

    assert "secret_firms_key_98765" not in str(exc_info.value)
    assert "***REDACTED***" in str(exc_info.value)
