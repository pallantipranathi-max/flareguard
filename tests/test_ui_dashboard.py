"""
Smoke tests for the interactive GIS Map & NDMA SOP Operator Dashboard (app/ui/dashboard.py).
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_dashboard_renders_gis_console_html() -> None:
    """Verify GET /dashboard returns 200 HTML containing Leaflet map and API hooks."""
    res = client.get("/dashboard")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "FlareGuard" in res.text
    assert "/api/v1/verify" in res.text
    assert "/api/v1/sop/query" in res.text
