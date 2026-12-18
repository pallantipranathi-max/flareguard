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


def test_login_issues_valid_jwt_token(client: TestClient) -> None:
    """Verify POST /auth/token returns a Bearer JWT for valid operator credentials."""
    response = client.post(
        "/auth/token",
        json={"username": "ndma_officer", "password": "securepassword123"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert len(body["access_token"]) > 20


def test_login_rejects_invalid_credentials(client: TestClient) -> None:
    """Verify POST /auth/token rejects unknown users or wrong passwords with 401."""
    response = client.post(
        "/auth/token",
        json={"username": "ndma_officer", "password": "wrong-password"},
    )
    assert response.status_code == 401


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
