"""
FastAPI application entry point for ThermoVerify AI + MCP (FlareGuard — SIH26162).

Configures application lifespan events, CORS middleware, security headers, request
correlation IDs, payload size limits, structured request logging, metrics, and routers.
"""

import re
import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth, health
from app.api.rag import router as rag_router
from app.api.verification import router as verification_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import get_runtime_metrics, logger, record_http_metric
from app.core.security import verify_access_token
from app.db.base import Base
from app.db.session import engine
from app.ui.dashboard import router as dashboard_router

MAX_REQUEST_BODY_BYTES = 1_048_576  # 1 MiB ceiling for telemetry payloads
UI_STATIC_DIR = Path(__file__).resolve().parent / "ui" / "static"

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

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class _PayloadTooLargeError(Exception):
    """Internal signal raised when a streaming request body exceeds MAX_REQUEST_BODY_BYTES."""


@app.middleware("http")
async def add_security_and_request_id_headers(request: Request, call_next):
    """Enforce 1 MiB body limit, sanitize X-Request-ID, log JSON telemetry, and set CSP."""
    start_ns = time.perf_counter_ns()
    raw_req_id = request.headers.get("X-Request-ID", "").strip()
    request_id = raw_req_id if _SAFE_REQUEST_ID_RE.match(raw_req_id) else uuid.uuid4().hex[:12]

    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_REQUEST_BODY_BYTES:
        record_http_metric(request.method, request.url.path, 413)
        return JSONResponse(
            status_code=413,
            content={"detail": "Request payload exceeds 1 MiB limit.", "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    bytes_received = 0
    overflowed = False
    original_receive = request._receive

    async def limited_receive():
        nonlocal bytes_received, overflowed
        message = await original_receive()
        if message["type"] == "http.request":
            bytes_received += len(message.get("body", b""))
            if bytes_received > MAX_REQUEST_BODY_BYTES:
                overflowed = True
                raise _PayloadTooLargeError()
        return message

    request._receive = limited_receive
    try:
        response = await call_next(request)
    except _PayloadTooLargeError:
        record_http_metric(request.method, request.url.path, 413)
        return JSONResponse(
            status_code=413,
            content={"detail": "Request payload exceeds 1 MiB limit.", "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    if overflowed or bytes_received > MAX_REQUEST_BODY_BYTES:
        record_http_metric(request.method, request.url.path, 413)
        return JSONResponse(
            status_code=413,
            content={"detail": "Request payload exceeds 1 MiB limit.", "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    duration_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
    record_http_metric(request.method, request.url.path, response.status_code)
    logger.info(
        "%s %s -> %s (%.2f ms)",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
        extra={
            "request_id": request_id,
            "structured": {
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        },
    )

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    fonts_css_host = "https://fonts." + "googleapis.com"
    fonts_bin_host = "https://fonts." + "gstatic.com"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' https://unpkg.com; "
        f"style-src 'self' 'unsafe-inline' https://unpkg.com {fonts_css_host}; "
        f"font-src 'self' {fonts_bin_host}; "
        "img-src 'self' data: https://*.tile.openstreetmap.org https://*.basemaps.cartocdn.com; "
        "frame-ancestors 'none'"
    )
    return response


@app.get("/metrics", tags=["System"])
def runtime_metrics(
    _current_user: str = Depends(verify_access_token),
) -> dict[str, dict[str, int]]:
    """Expose authenticated runtime HTTP and verification counters."""
    return {"counters": get_runtime_metrics()}


# Restrict CORS to explicitly configured origins without wildcard credentials
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)

# Register centralized JSON error handlers for domain exceptions
register_exception_handlers(app)

# Serve external dashboard script assets under /ui/static
UI_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/ui/static", StaticFiles(directory=str(UI_STATIC_DIR)), name="ui-static")

# Mount core system, authentication, verification, RAG, and GIS UI routers
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(rag_router)
app.include_router(verification_router)
app.include_router(dashboard_router)
