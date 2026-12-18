"""
JWT authentication endpoints for disaster-response operators and telemetry clients.
"""

import hmac
import time
from collections import defaultdict, deque

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, verify_access_token

router = APIRouter(prefix="/auth", tags=["Authentication"])

LOGIN_RATE_LIMIT_MAX_ATTEMPTS = 10
LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60.0
_login_attempts_by_ip: dict[str, deque[float]] = defaultdict(deque)


def reset_login_rate_limiter() -> None:
    """Clear in-memory login attempt counters (used by test fixtures)."""
    _login_attempts_by_ip.clear()


def _enforce_login_rate_limit(client_ip: str) -> None:
    """Enforce a sliding-window per-IP rate limit on login attempts."""
    now = time.monotonic()
    attempts = _login_attempts_by_ip[client_ip]
    while attempts and now - attempts[0] > LOGIN_RATE_LIMIT_WINDOW_SECONDS:
        attempts.popleft()
    if len(attempts) >= LOGIN_RATE_LIMIT_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Try again in 60 seconds.",
        )
    attempts.append(now)


class TokenRequest(BaseModel):
    """Credentials payload submitted by an operator or automated client."""

    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)


class TokenResponse(BaseModel):
    """Signed JWT Bearer token returned upon successful authentication."""

    access_token: str
    token_type: str = "bearer"


def _verify_operator_credentials(username: str, password: str, settings: Settings) -> bool:
    """Verify operator username and password against configured bcrypt hash (fail-closed)."""
    if not settings.OPERATOR_USERNAME or not settings.OPERATOR_PASSWORD_HASH:
        return False

    clean_user_bytes = username.strip().encode("utf-8")
    expected_user_bytes = settings.OPERATOR_USERNAME.encode("utf-8")
    if not hmac.compare_digest(clean_user_bytes, expected_user_bytes):
        return False

    try:
        return bcrypt.checkpw(
            password.encode("utf-8"),
            settings.OPERATOR_PASSWORD_HASH.encode("utf-8"),
        )
    except ValueError:
        return False


@router.post("/token", response_model=TokenResponse)
def login_for_access_token(
    payload: TokenRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Authenticate operator credentials and issue a time-bounded JWT access token."""
    client_ip = request.client.host if request.client else "unknown"
    _enforce_login_rate_limit(client_ip)

    if not _verify_operator_credentials(payload.username, payload.password, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid operator credentials.",
        )

    token = create_access_token(subject=payload.username.strip(), settings=settings)
    return TokenResponse(access_token=token)


@router.get("/me")
def read_current_operator(current_user: str = Depends(verify_access_token)) -> dict[str, str]:
    """Verify a Bearer JWT token and return the authenticated operator identity."""
    return {"operator": current_user, "status": "authenticated"}


def _check_login_rate_limit(client_ip: str) -> None:
    """Reject requests if client_ip has exceeded failed login attempts in the window."""
    now = time.monotonic()
    attempts = _login_attempts_by_ip.get(client_ip)
    if not attempts:
        return
    while attempts and now - attempts[0] > LOGIN_RATE_LIMIT_WINDOW_SECONDS:
        attempts.popleft()
    if not attempts:
        _login_attempts_by_ip.pop(client_ip, None)
        return
    if len(attempts) >= LOGIN_RATE_LIMIT_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed authentication attempts. Try again in 60 seconds.",
        )


def _record_failed_login(client_ip: str) -> None:
    """Record a failed login timestamp for sliding-window rate limiting."""
    _login_attempts_by_ip[client_ip].append(time.monotonic())
