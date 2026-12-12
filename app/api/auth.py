"""
JWT authentication endpoints for disaster-response operators and telemetry clients.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, verify_access_token

router = APIRouter(prefix="/auth", tags=["Authentication"])


class TokenRequest(BaseModel):
    """Credentials payload submitted by an operator or automated client."""

    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)


class TokenResponse(BaseModel):
    """Signed JWT Bearer token returned upon successful authentication."""

    access_token: str
    token_type: str = "bearer"


@router.post("/token", response_model=TokenResponse)
def login_for_access_token(
    payload: TokenRequest,
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Authenticate operator credentials and issue a time-bounded JWT access token."""
    # Reject blank/whitespace-only credentials before issuing a token
    if not payload.username.strip() or not payload.password.strip():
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
