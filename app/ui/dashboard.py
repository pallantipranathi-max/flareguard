"""
Interactive Leaflet.js GIS Map & NDMA SOP Operator Dashboard (app/ui/dashboard.py).
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["Operator GIS Dashboard"])

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "dashboard.html"


@router.get("/dashboard", response_class=HTMLResponse)
def render_operator_dashboard() -> HTMLResponse:
    """Render the interactive Leaflet.js GIS Map & NDMA SOP Operator Console."""
    return HTMLResponse(content=TEMPLATE_PATH.read_text(encoding="utf-8"))
