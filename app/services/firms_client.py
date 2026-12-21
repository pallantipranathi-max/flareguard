"""
NASA FIRMS satellite thermal telemetry parser and async Area API client.

Supports both raw NASA FIRMS NRT CSV feeds (acq_date, acq_time, frp, bright_ti4)
and FlareGuard normalized CSV exports, converting rows into validated Pydantic schemas.
"""

import csv
import io
import time
from collections import OrderedDict
from datetime import UTC, datetime

import httpx
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.exceptions import InvalidTelemetryError
from app.schemas.telemetry import HotspotIngestRequest

FIRMS_AREA_API_BASE = "https://firms.modaps." + "eosdis.nasa.gov/api/area/csv"
FIRMS_CACHE_TTL_SECONDS = 300.0  # 5-minute TTL cache per (bbox, days) to protect NASA quota
FIRMS_CACHE_MAX_ENTRIES = 64  # Bounded LRU ceiling to prevent unbounded memory growth (C7)
_firms_live_cache: OrderedDict[tuple[str, str, int], tuple[float, list[HotspotIngestRequest]]] = (
    OrderedDict()
)

_CONFIDENCE_TEXT_MAP: dict[str, int] = {
    "l": 20,
    "low": 20,
    "n": 55,
    "nominal": 55,
    "h": 90,
    "high": 90,
}


def _parse_confidence(raw_value: str | None) -> int:
    """Normalize numeric percentages or VIIRS categorical confidence flags to 0-100."""
    if raw_value is None or not str(raw_value).strip():
        raise ValueError("Missing confidence value in FIRMS telemetry row.")

    cleaned = str(raw_value).strip().lower()
    if cleaned in _CONFIDENCE_TEXT_MAP:
        return _CONFIDENCE_TEXT_MAP[cleaned]

    numeric = int(float(cleaned))
    return max(0, min(100, numeric))


def _parse_acquired_at(row: dict[str, str]) -> datetime:
    """Parse ISO acquired_at timestamp or combine NASA FIRMS acq_date + acq_time (UTC)."""
    if row.get("acquired_at"):
        parsed = datetime.fromisoformat(row["acquired_at"].strip())
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    acq_date = row["acq_date"].strip()
    acq_time = row.get("acq_time", "0000").strip().zfill(4)
    dt = datetime.strptime(f"{acq_date} {acq_time}", "%Y-%m-%d %H%M")
    return dt.replace(tzinfo=UTC)


def parse_firms_csv(csv_text: str) -> list[HotspotIngestRequest]:
    """Parse raw NASA FIRMS CSV text into validated HotspotIngestRequest objects."""
    stripped = csv_text.strip()
    if not stripped:
        return []

    reader = csv.DictReader(io.StringIO(stripped))
    hotspots: list[HotspotIngestRequest] = []

    for index, row in enumerate(reader, start=1):
        try:
            frp_raw = row.get("frp_mw") or row["frp"]
            brightness_raw = row.get("brightness_k") or row.get("bright_ti4") or row["brightness"]
            hotspot = HotspotIngestRequest(
                id=row.get("id") or None,
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                frp_mw=float(frp_raw),
                brightness_k=float(brightness_raw),
                confidence=_parse_confidence(row.get("confidence")),
                satellite=(row.get("satellite") or "VIIRS_SNPP").strip(),
                acquired_at=_parse_acquired_at(row),
            )
            hotspots.append(hotspot)
        except (KeyError, ValueError, ValidationError) as exc:
            raise InvalidTelemetryError(
                f"Malformed FIRMS telemetry on CSV row {index}: {exc}"
            ) from exc

    return hotspots


async def fetch_live_firms_hotspots(
    bbox: str = "68.0,6.0,97.5,37.5",
    days: int = 1,
    settings: Settings | None = None,
) -> list[HotspotIngestRequest]:
    """Fetch near-real-time VIIRS hotspots from NASA FIRMS Area API with bounded LRU TTL cache."""
    cfg = settings or get_settings()
    if not cfg.NASA_FIRMS_MAP_KEY:
        raise InvalidTelemetryError("NASA_FIRMS_MAP_KEY is not configured in environment.")

    cache_key = (cfg.NASA_FIRMS_MAP_KEY, bbox, days)
    now = time.monotonic()
    cached = _firms_live_cache.get(cache_key)
    if cached is not None:
        if (now - cached[0]) < FIRMS_CACHE_TTL_SECONDS:
            _firms_live_cache.move_to_end(cache_key)
            return list(cached[1])
        _firms_live_cache.pop(cache_key, None)

    url = f"{FIRMS_AREA_API_BASE}/{cfg.NASA_FIRMS_MAP_KEY}/VIIRS_SNPP_NRT/{bbox}/{days}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        safe_msg = str(exc).replace(cfg.NASA_FIRMS_MAP_KEY, "***REDACTED***")
        raise InvalidTelemetryError(f"NASA FIRMS API request failed: {safe_msg}") from None

    parsed = parse_firms_csv(response.text)
    _firms_live_cache[cache_key] = (now, parsed)
    _firms_live_cache.move_to_end(cache_key)
    while len(_firms_live_cache) > FIRMS_CACHE_MAX_ENTRIES:
        _firms_live_cache.popitem(last=False)
    return list(parsed)
