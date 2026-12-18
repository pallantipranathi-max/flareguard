"""
Shared pytest fixtures for ThermoVerify AI (FlareGuard) unit and API integration tests.
"""

from collections.abc import Generator

import bcrypt
import pytest
from fastapi.testclient import TestClient

from app.api.auth import reset_login_rate_limiter
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app

_TEST_PASSWORD_HASH = bcrypt.hashpw(b"securepassword123", bcrypt.gensalt()).decode("utf-8")


@pytest.fixture(autouse=True)
def configure_test_operator(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """Configure a valid bcrypt operator hash for isolated pytest execution."""
    monkeypatch.setenv("OPERATOR_USERNAME", "ndma_officer")
    monkeypatch.setenv("OPERATOR_PASSWORD_HASH", _TEST_PASSWORD_HASH)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    reset_login_rate_limiter()


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient instance for synchronous endpoint testing."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    """Generate valid Bearer JWT authorization headers for protected test endpoints."""
    token = create_access_token(subject="ndma_operator_test")
    return {"Authorization": f"Bearer {token}"}
