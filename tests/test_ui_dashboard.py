"""
Smoke and contract tests for the operator dashboard (app/ui/dashboard.py and its template).

These tests check the served HTML: the sign-in flow, the element IDs the script depends on,
the layout priority, escaping of server text, and the security posture of the page.
They do not execute JavaScript; syntax is checked in CI by parsing the inline script.
"""

import re

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

# Every element ID that the inline script reads or writes.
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

# Functions the page relies on, including the security helpers.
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


def _script_body(html: str) -> str:
    match = re.search(r"<script>(.*?)</script>", html, re.S)
    assert match, "dashboard must contain an inline script"
    return match.group(1)


def test_dashboard_renders_html_with_api_hooks() -> None:
    """Verify GET /dashboard returns HTML that names the product and the API routes it calls."""
    res = client.get("/dashboard")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "FlareGuard" in res.text
    assert "/api/v1/verify" in res.text
    assert "/api/v1/sop/query" in res.text


def test_dashboard_offers_sign_in_before_any_data_call() -> None:
    """Verify the page renders a sign-in form and posts credentials to /auth/token."""
    html = _page()
    assert 'id="login-form"' in html
    assert 'onsubmit="signIn(event)"' in html
    assert "/auth/token" in html


def test_dashboard_attaches_bearer_token_to_every_api_call() -> None:
    """Verify every /api/v1 fetch in the script passes headers from authHeaders()."""
    script = _script_body(_page())
    api_calls = re.findall(r'fetch\(\s*"(/api/v1[^"]*)"[^;]*?\)', script, re.S)
    assert api_calls, "expected /api/v1 fetch calls in the script"
    for path in api_calls:
        block = re.search(rf'fetch\(\s*"{re.escape(path)}".*?\)\s*;', script, re.S)
        assert block is not None
        assert "authHeaders(" in block.group(0), f"{path} call does not send the token"


def test_dashboard_does_not_sign_in_automatically() -> None:
    """Verify the page never calls /auth/token on load, so no credential is shipped or reused."""
    script = _script_body(_page())
    startup = script[script.find("DOMContentLoaded") :]
    assert "signIn(" not in startup
    assert "/auth/token" not in startup


def test_dashboard_ships_no_credentials() -> None:
    """Verify the page contains no password value and no known development password."""
    html = _page()
    assert "securepassword123" not in html
    assert not re.search(r'value="[^"]*pass', html, re.I)
    assert "OPERATOR_PASSWORD" not in html


def test_dashboard_contains_every_element_the_script_depends_on() -> None:
    """Verify each element ID read or written by the script exists in the markup."""
    html = _page()
    for element_id in REQUIRED_IDS:
        assert f'id="{element_id}"' in html, f"missing element #{element_id}"


def test_dashboard_defines_every_required_function() -> None:
    """Verify the script defines each function the page's controls and renderers call."""
    script = _script_body(_page())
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
    script = _script_body(_page())
    for renderer in ("renderVerificationCard", "renderSopCard", "renderApiError"):
        body = script[script.find(f"function {renderer}") :]
        body = body[: body.find("\n    }\n")]
        assert "esc(" in body, f"{renderer} does not escape server text"


def test_dashboard_uses_only_approved_external_hosts() -> None:
    """Verify external resources come from hosts the CSP allows: unpkg, Google Fonts, OSM tiles."""
    html = _page()
    hosts = set(re.findall(r"https://([a-zA-Z0-9.-]+)", html))
    allowed = {"unpkg.com", "fonts.googleapis.com", "fonts.gstatic.com", "*"}
    assert hosts <= allowed | {"{s}.tile.openstreetmap.org"} | {"tile.openstreetmap.org"}, hosts


def test_palette_avoids_cyan_and_emerald() -> None:
    """Verify the page uses the agreed warm palette and no cyan or emerald accents."""
    html = _page().lower()
    for banned in ("#22d3ee", "#06b6d4", "#10b981", "#34d399", "#50c878"):
        assert banned not in html
    assert "#f97316" in html  # signal amber
    assert "#dc2626" in html  # crimson alert
