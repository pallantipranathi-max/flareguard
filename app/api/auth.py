"""
JWT authentication, durable rate limiting, and revocation endpoints for operators.
"""

import hmac
from datetime import UTC, datetime, timedelta

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import (
    bearer_scheme,
    create_access_token,
    decode_access_token_claims,
    revoke_token_jti,
    verify_access_token,
)
from app.db.models import LoginAttempt
from app.db.session import SessionLocal, get_db

router = APIRouter(prefix="/auth", tags=["Authentication"])

LOGIN_RATE_LIMIT_MAX_ATTEMPTS = 10
LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60


def reset_login_rate_limiter() -> None:
    """Clear persisted login attempt counters (used by test fixtures)."""
    try:
        with SessionLocal() as db:
            db.execute(delete(LoginAttempt))
            db.commit()
    except SQLAlchemyError:
        pass


def _check_login_rate_limit(db: Session, client_ip: str) -> None:
    """Reject requests if client_ip has exceeded failed login attempts in the window."""
    cutoff = datetime.now(UTC) - timedelta(seconds=LOGIN_RATE_LIMIT_WINDOW_SECONDS)
    db.execute(delete(LoginAttempt).where(LoginAttempt.attempted_at < cutoff))
    db.commit()

    recent_count = (
        db.scalar(
            select(func.count(LoginAttempt.id)).where(
                LoginAttempt.client_ip == client_ip,
                LoginAttempt.attempted_at >= cutoff,
            )
        )
        or 0
    )
    if recent_count >= LOGIN_RATE_LIMIT_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed authentication attempts. Try again in 60 seconds.",
        )


def _record_failed_login(db: Session, client_ip: str) -> None:
    """Persist a failed login timestamp for sliding-window rate limiting."""
    db.add(LoginAttempt(client_ip=client_ip, attempted_at=datetime.now(UTC)))
    db.commit()


def _clear_failed_logins(db: Session, client_ip: str) -> None:
    """Clear failed login records for client_ip after successful authentication."""
    db.execute(delete(LoginAttempt).where(LoginAttempt.client_ip == client_ip))
    db.commit()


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
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Authenticate operator credentials and issue a time-bounded JWT access token."""
    client_ip = request.client.host if request.client else "unknown"
    _check_login_rate_limit(db, client_ip)

    if not _verify_operator_credentials(payload.username, payload.password, settings):
        _record_failed_login(db, client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid operator credentials.",
        )

    _clear_failed_logins(db, client_ip)
    token = create_access_token(subject=payload.username.strip(), settings=settings)
    return TokenResponse(access_token=token)


@router.post("/logout")
def logout_access_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Revoke the caller's active Bearer JWT immediately."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    claims = decode_access_token_claims(credentials.credentials, settings=settings)
    revoke_token_jti(str(claims["jti"]), float(claims["exp"]))
    return {"status": "revoked", "operator": str(claims["sub"])}


@router.get("/me")
def read_current_operator(current_user: str = Depends(verify_access_token)) -> dict[str, str]:
    """Verify a Bearer JWT token and return the authenticated operator identity."""
    return {"operator": current_user, "status": "authenticated"}
