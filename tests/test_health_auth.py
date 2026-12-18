"""
Integration tests for system health check and JWT operator authentication endpoints.
"""

from fastapi.testclient import TestClient


def test_health_endpoint_returns_healthy(client: TestClient) -> None:
    """Verify GET /health returns 200 OK with expected service metadata."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "app_name" in data
    assert "version" in data
    assert "timestamp" in data


def test_login_rejects_invalid_credentials(client: TestClient) -> None:
    """Verify POST /auth/token rejects wrong passwords and non-ASCII usernames with 401."""
    bad_pw = client.post(
        "/auth/token",
        json={"username": "ndma_officer", "password": "wrong-password"},
    )
    assert bad_pw.status_code == 401

    non_ascii = client.post(
        "/auth/token",
        json={"username": "ñandú", "password": "securepassword123"},
    )
    assert non_ascii.status_code == 401


def test_protected_me_endpoint_requires_token(client: TestClient) -> None:
    """Verify GET /auth/me rejects unauthenticated requests with 401 Unauthorized."""
    response = client.get("/auth/me")
    assert response.status_code == 401


def test_protected_me_endpoint_accepts_valid_token(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Verify GET /auth/me authenticates valid Bearer tokens and returns operator identity."""
    response = client.get("/auth/me", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == {
        "operator": "ndma_operator_test",
        "status": "authenticated",
    }


def test_production_rejects_default_jwt_secret() -> None:
    """Verify non-development environments refuse default or short JWT secrets."""
    import pytest

    from app.core.config import Settings

    insecure_cfg = Settings(
        ENVIRONMENT="production",
        JWT_SECRET_KEY="dev-insecure-secret-change-in-production",
    )
    with pytest.raises(RuntimeError, match="Insecure JWT_SECRET_KEY"):
        insecure_cfg.validate_for_environment()


def test_cors_rejects_unlisted_origin(client: TestClient) -> None:
    """Verify CORS preflight does not reflect unlisted origins."""
    response = client.options(
        "/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in response.headers
