"""
Smoke and contract tests for the operator dashboard (app/ui/dashboard.py and its assets).
"""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

DASHBOARD_JS_PATH = (
    Path(__file__).resolve().parent.parent / "app" / "ui" / "static" / "dashboard.js"
)

REQUIRED_IDS = [
    "login-form",
    "login-status",
    "op-user",
    "op-pass",
    "login-btn",
    "kpi-facilities",
    "kpi-events",
    "kpi-anomalies",
    "kpi-rate",
    "kpi-suppressed-sub",
    "audit-ts",
    "clock",
    "lat",
    "lon",
    "frp",
    "verify-btn",
    "verify-card-container",
    "map",
    "map-status",
    "sop-query",
    "sop-btn",
    "sop-card-container",
]

REQUIRED_FUNCTIONS = [
    "signIn",
    "authHeaders",
    "setLoginStatus",
    "renderApiError",
    "esc",
    "initMap",
    "fillPreset",
    "refreshDashboard",
    "submitHotspot",
    "renderVerificationCard",
    "askSop",
    "renderSopCard",
    "showError",
    "tickClock",
]


def _page() -> str:
    res = client.get("/dashboard")
    assert res.status_code == 200
    return res.text


def _script_body() -> str:
    res = client.get("/ui/static/dashboard.js")
    assert res.status_code == 200
    return res.text


def test_dashboard_renders_html_with_api_hooks() -> None:
    """Verify GET /dashboard returns HTML that references external dashboard.js and no inline JS."""
    res = client.get("/dashboard")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "FlareGuard" in res.text
    assert 'src="/ui/static/dashboard.js"' in res.text
    assert "<script>" not in res.text
    csp = res.headers.get("content-security-policy", "")
    script_src = next(
        (part for part in csp.split(";") if part.strip().startswith("script-src")), ""
    )
    assert "'unsafe-inline'" not in script_src

    script = _script_body()
    assert "/api/v1/verify" in script
    assert "/api/v1/sop/query" in script


def test_dashboard_offers_sign_in_before_any_data_call() -> None:
    """Verify the page renders a sign-in form and external script posts to /auth/token."""
    html = _page()
    script = _script_body()
    assert 'id="login-form"' in html
    assert "/auth/token" in script


def test_dashboard_attaches_bearer_token_to_every_api_call() -> None:
    """Verify every /api/v1 fetch in the script passes headers from authHeaders()."""
    script = _script_body()
    api_calls = re.findall(r'fetch\(\s*"(/api/v1[^"]*)"[^;]*?\)', script, re.S)
    assert api_calls, "expected /api/v1 fetch calls in the script"
    for path in api_calls:
        block = re.search(rf'fetch\(\s*"{re.escape(path)}".*?\)\s*;', script, re.S)
        assert block is not None
        assert "authHeaders(" in block.group(0), f"{path} call does not send the token"


def test_dashboard_does_not_sign_in_automatically() -> None:
    """Verify the page never calls /auth/token on load, so no credential is shipped or reused."""
    script = _script_body()
    startup = script[script.find("DOMContentLoaded") :]
    assert "signIn(" not in startup
    assert "/auth/token" not in startup


def test_dashboard_ships_no_credentials() -> None:
    """Verify the page and script contain no password value and no known development password."""
    combined = _page() + "\n" + _script_body()
    assert "securepassword123" not in combined
    assert not re.search(r'value="[^"]*pass', combined, re.I)
    assert "OPERATOR_PASSWORD" not in combined


def test_dashboard_contains_every_element_the_script_depends_on() -> None:
    """Verify each element ID read or written by the script exists in the markup."""
    html = _page()
    for element_id in REQUIRED_IDS:
        assert f'id="{element_id}"' in html, f"missing element #{element_id}"


def test_dashboard_defines_every_required_function() -> None:
    """Verify the script defines each function the page's controls and renderers call."""
    script = _script_body()
    for name in REQUIRED_FUNCTIONS:
        assert re.search(rf"function {name}\s*\(", script), f"missing function {name}()"


def test_verdict_comes_first_then_map_then_protocol() -> None:
    """Verify the layout priority: verdict first, map second, protocol copilot third."""
    html = _page()
    verdict = html.index('id="verdict-title"')
    map_panel = html.index('id="map-title"')
    protocol = html.index('id="sop-title"')
    assert verdict < map_panel < protocol


def test_server_text_is_escaped_before_it_reaches_the_page() -> None:
    """Verify render functions pass server strings through esc() and not raw interpolation."""
    script = _script_body()
    for renderer in ("renderVerificationCard", "renderSopCard", "renderApiError"):
        body = script[script.find(f"function {renderer}") :]
        body = body[: body.find("\n}\n")]
        assert "esc(" in body, f"{renderer} does not escape server text"


def test_dashboard_uses_only_approved_external_hosts() -> None:
    """Verify external resources come from hosts the CSP allows: unpkg, Google Fonts, OSM tiles."""
    combined = _page() + "\n" + _script_body()
    hosts = set(re.findall(r"https://([a-zA-Z0-9.-]+)", combined))
    allowed = {"unpkg.com", "fonts.googleapis.com", "fonts.gstatic.com", "*"}
    assert hosts <= allowed | {"{s}.tile.openstreetmap.org"} | {"tile.openstreetmap.org"}, hosts


def test_palette_avoids_cyan_and_emerald() -> None:
    """Verify the page uses the agreed warm palette and no cyan or emerald accents."""
    combined = (_page() + "\n" + _script_body()).lower()
    for banned in ("#22d3ee", "#06b6d4", "#10b981", "#34d399", "#50c878"):
        assert banned not in combined
    assert "#f97316" in combined
    assert "#dc2626" in combined
