"""
Interactive Leaflet.js GIS Map & NDMA SOP Operator Dashboard (app/ui/dashboard.py).
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

router = APIRouter(tags=["Operator GIS Dashboard"])

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "dashboard.html"


@router.get("/", include_in_schema=False)
def redirect_root_to_dashboard() -> RedirectResponse:
    """Redirect root URL directly to the interactive GIS Command Console."""
    return RedirectResponse(url="/dashboard")


@router.get("/dashboard", response_class=HTMLResponse)
def render_operator_dashboard() -> HTMLResponse:
    """Render the interactive Leaflet.js GIS Map & NDMA SOP Operator Console."""
    return HTMLResponse(content=TEMPLATE_PATH.read_text(encoding="utf-8"))
