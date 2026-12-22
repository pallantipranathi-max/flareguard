"""
Offline unit and integration tests for FlareGuard's FastMCP server (mcp_server/server.py).
"""

import asyncio
import json
from collections.abc import Generator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.base import Base
from app.db.models import Facility
from mcp_server import server as mcp_mod


@pytest.fixture
def isolated_mcp_db(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """Patch mcp_server.server.SessionLocal to use an isolated in-memory SQLite database."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    db: Session = TestingSessionLocal()
    db.add(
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
    db.commit()
    db.close()

    monkeypatch.setattr(mcp_mod, "SessionLocal", TestingSessionLocal)
    try:
        yield
    finally:
        Base.metadata.drop_all(bind=engine)


def test_mcp_verify_hotspot_requires_valid_token(
    isolated_mcp_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify verify_hotspot rejects missing or invalid bearer tokens."""
    monkeypatch.delenv("FLAREGUARD_MCP_TOKEN", raising=False)
    with pytest.raises(PermissionError):
        mcp_mod.verify_hotspot(
            latitude=17.5325,
            longitude=78.2645,
            frp_mw=170.0,
        )

    monkeypatch.setenv("FLAREGUARD_MCP_TOKEN", "invalid.jwt.token")
    with pytest.raises(PermissionError):
        mcp_mod.verify_hotspot(
            latitude=17.5325,
            longitude=78.2645,
            frp_mw=170.0,
        )


def test_mcp_spatial_and_verify_tools_and_resource(
    isolated_mcp_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify check_osm_facility, env-authenticated verify_hotspot, history, and stats resource."""
    spatial_res = mcp_mod.check_osm_facility(latitude=17.5325, longitude=78.2645)
    assert spatial_res["matched_facility_id"] == "OSM-HYD-PATANCHERU"
    assert spatial_res["is_inside_polygon"] is True

    token = create_access_token("ndma_officer")
    monkeypatch.setenv("FLAREGUARD_MCP_TOKEN", token)
    verify_res = mcp_mod.verify_hotspot(
        latitude=17.5325,
        longitude=78.2645,
        frp_mw=170.0,
        acquired_at_iso="2026-12-16T13:00:00Z",
    )
    assert verify_res["classification"] == "CONFIRMED_INDUSTRIAL_ANOMALY"
    assert verify_res["alert_suppressed"] is False

    history_res = mcp_mod.get_persistence_history(latitude=17.5325, longitude=78.2645, frp_mw=170.0)
    assert "persistence_ratio" in history_res
    assert "frp_zscore" in history_res

    summary_raw = mcp_mod.get_stats_summary_resource()
    summary = json.loads(summary_raw)
    assert summary["facilities_monitored"] == 1
    assert summary["total_events"] == 1
    assert summary["confirmed_anomalies"] == 1


def test_mcp_retrieve_emergency_sop_tool() -> None:
    """Verify retrieve_emergency_sop returns page-cited NDMA SOP guidance."""
    res = asyncio.run(
        mcp_mod.retrieve_emergency_sop(
            query="What is the evacuation perimeter for Patancheru chemical fire?",
            top_k=2,
        )
    )
    assert res["abstained"] is False
    assert len(res["citations"]) == 2
    assert res["citations"][0]["doc_id"] == "NDMA-SOP-CHEM-01"
