"""
FastAPI application entry point for ThermoVerify AI + MCP (FlareGuard — SIH26162).

Configures application lifespan events, CORS middleware, domain exception handlers,
and core REST API routers.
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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and shutdown lifecycle hooks for the FlareGuard server."""
    active_settings = get_settings()
    active_settings.validate_for_environment()
    if active_settings.ENVIRONMENT == "development":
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
    lifespan=lifespan,
)

# Enable CORS for local GIS dashboard and external client testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# Register centralized JSON error handlers for domain exceptions
register_exception_handlers(app)

# Mount core system and authentication routers
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(rag_router)
app.include_router(verification_router)
app.include_router(dashboard_router)
