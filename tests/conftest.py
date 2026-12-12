"""
Shared pytest fixtures for ThermoVerify AI (FlareGuard) unit and API integration tests.
"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app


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
