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
from app.ui.dashboard import router as dashboard_router

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and shutdown lifecycle hooks for the FlareGuard server."""
    logger.info(
        "Starting %s v%s [%s]",
        settings.APP_NAME,
        settings.APP_VERSION,
        settings.ENVIRONMENT,
    )
    yield
    logger.info("Shutting down %s cleanly.", settings.APP_NAME)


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
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register centralized JSON error handlers for domain exceptions
register_exception_handlers(app)

# Mount core system and authentication routers
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(rag_router)
app.include_router(verification_router)
app.include_router(dashboard_router)
