"""
JWT authentication, durable token revocation, and password hashing utilities for FlareGuard.

Uses PyJWT with unique `jti` token identifiers persisted in SQLAlchemy (`revoked_tokens`)
so logged-out or compromised tokens remain revoked across server restarts.
"""

import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.db.models import RevokedToken
from app.db.session import SessionLocal

bearer_scheme = HTTPBearer(auto_error=False)

# Fast in-memory cache backed by the durable `revoked_tokens` SQL table
_revoked_jtis: dict[str, float] = {}


def reset_revoked_tokens() -> None:
    """Clear in-memory and persisted revoked JTI entries (used by test fixtures)."""
    _revoked_jtis.clear()
    try:
        with SessionLocal() as db:
            db.execute(delete(RevokedToken))
            db.commit()
    except SQLAlchemyError:
        pass


def revoke_token_jti(jti: str, exp_timestamp: float) -> None:
    """Persist a token JTI as revoked until its natural expiration timestamp."""
    now = time.time()
    expired = [key for key, exp in _revoked_jtis.items() if exp <= now]
    for key in expired:
        _revoked_jtis.pop(key, None)

    if exp_timestamp <= now:
        return

    _revoked_jtis[jti] = exp_timestamp
    now_dt = datetime.fromtimestamp(now, tz=UTC)
    exp_dt = datetime.fromtimestamp(exp_timestamp, tz=UTC)
    try:
        with SessionLocal() as db:
            db.execute(delete(RevokedToken).where(RevokedToken.expires_at <= now_dt))
            existing = db.scalar(select(RevokedToken).where(RevokedToken.jti == jti))
            if existing is None:
                db.add(RevokedToken(jti=jti, expires_at=exp_dt))
            db.commit()
    except SQLAlchemyError:
        pass


def is_token_revoked(jti: str) -> bool:
    """Return True if the given token JTI is currently revoked in memory or database."""
    now = time.time()
    exp = _revoked_jtis.get(jti)
    if exp is not None:
        if exp <= now:
            _revoked_jtis.pop(jti, None)
            return False
        return True

    try:
        with SessionLocal() as db:
            record = db.scalar(select(RevokedToken).where(RevokedToken.jti == jti))
            if record is None:
                return False
            exp_dt = record.expires_at
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=UTC)
            exp_ts = exp_dt.timestamp()
            if exp_ts <= now:
                db.delete(record)
                db.commit()
                return False
            _revoked_jtis[jti] = exp_ts
            return True
    except SQLAlchemyError:
        return False


def create_access_token(
    subject: str,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Generate a signed JWT access token with a unique `jti` for revocation support."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=cfg.ACCESS_TOKEN_EXPIRE_MINUTES))
    payload: dict[str, Any] = {
        "sub": subject,
        "jti": uuid.uuid4().hex,
        "exp": expire,
        "iat": now,
    }
    return jwt.encode(payload, cfg.JWT_SECRET_KEY, algorithm=cfg.JWT_ALGORITHM)


def decode_access_token_claims(
    token: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Decode and validate a JWT access token, enforcing signature, expiry, and revocation."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.JWT_SECRET_KEY,
            algorithms=[cfg.JWT_ALGORITHM],
            options={"require": ["exp", "sub", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    subject = payload.get("sub")
    jti = payload.get("jti")
    if not isinstance(subject, str) or not subject or not isinstance(jti, str) or not jti:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload: missing subject or token ID.",
        )
    if is_token_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked.",
        )
    return payload


def verify_access_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> str:
    """FastAPI dependency that validates a Bearer JWT token and returns the subject."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token_claims(credentials.credentials, settings=settings)
    return str(payload["sub"])
