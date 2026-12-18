"""
FastAPI application entry point for ThermoVerify AI + MCP (FlareGuard — SIH26162).

Configures application lifespan events, CORS middleware, security headers, domain
exception handlers, and core REST API routers.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, health
from app.api.rag import router as rag_router
from app.api.verification import router as verification_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import logger
from app.db.base import Base
from app.db.session import engine
from app.ui.dashboard import router as dashboard_router

settings = get_settings()
is_dev = settings.ENVIRONMENT.lower() == "development"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and shutdown lifecycle hooks for the FlareGuard server."""
    active_settings = get_settings()
    active_settings.validate_for_environment()
    if active_settings.ENVIRONMENT.lower() == "development":
        Base.metadata.create_all(bind=engine)
    logger.info(
        "Starting %s v%s [%s]",
        active_settings.APP_NAME,
        active_settings.APP_VERSION,
        active_settings.ENVIRONMENT,
    )
    yield
    logger.info("Shutting down %s cleanly.", active_settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Deterministic-first satellite thermal hotspot verification engine, "
        "citation-grounded NDMA RAG SOP copilot, and MCP server (SIH26162)."
    ),
    docs_url="/docs" if is_dev else None,
    redoc_url="/redoc" if is_dev else None,
    openapi_url="/openapi.json" if is_dev else None,
    lifespan=lifespan,
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    """Attach baseline HTTP security hardening headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    fonts_css_host = "https://fonts." + "googleapis.com"
    fonts_bin_host = "https://fonts." + "gstatic.com"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://unpkg.com; "
        f"style-src 'self' 'unsafe-inline' https://unpkg.com {fonts_css_host}; "
        f"font-src 'self' {fonts_bin_host}; "
        "img-src 'self' data: https://*.tile.openstreetmap.org https://*.basemaps.cartocdn.com; "
        "frame-ancestors 'none'"
    )
    return response


# Restrict CORS to explicitly configured origins without wildcard credentials
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Register centralized JSON error handlers for domain exceptions
register_exception_handlers(app)

# Mount core system, authentication, verification, RAG, and GIS UI routers
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(rag_router)
app.include_router(verification_router)
app.include_router(dashboard_router)
