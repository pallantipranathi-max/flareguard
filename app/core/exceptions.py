"""
Custom domain exceptions and FastAPI error handlers for FlareGuard.

Ensures predictable, machine-readable JSON error responses across all REST endpoints.
"""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class FlareGuardError(Exception):
    """Base exception for all ThermoVerify AI domain errors."""

    def __init__(self, message: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class InvalidTelemetryError(FlareGuardError):
    """Raised when satellite coordinates or FRP readings fall outside valid physical bounds."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY)


class FacilityNotFoundError(FlareGuardError):
    """Raised when a requested industrial facility ID does not exist."""

    def __init__(self, facility_id: str) -> None:
        super().__init__(
            message=f"Industrial facility '{facility_id}' not found in registry.",
            status_code=status.HTTP_404_NOT_FOUND,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach domain exception handlers to the FastAPI application instance."""

    @app.exception_handler(FlareGuardError)
    async def flareguard_exception_handler(
        request: Request, exc: FlareGuardError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.__class__.__name__,
                "detail": exc.message,
                "path": str(request.url.path),
            },
        )
