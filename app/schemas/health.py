"""
Pydantic response schema for the FlareGuard system health endpoint.
"""

from datetime import datetime

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Structured heartbeat payload confirming service liveness and configuration."""

    status: str
    app_name: str
    version: str
    environment: str
    timestamp: datetime
