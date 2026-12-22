"""
Structured JSON logging and in-process request/verdict metrics for FlareGuard.
"""

import json
import logging
import sys
import time
from collections import Counter
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any


class _JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON log records with correlation metadata."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        extra_fields = getattr(record, "structured", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        return json.dumps(payload, default=str)


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure root application logger with structured JSON formatting."""
    app_logger = logging.getLogger("flareguard")
    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(_JsonLogFormatter())
        app_logger.addHandler(handler)
    app_logger.setLevel(level)
    app_logger.propagate = False
    return app_logger


logger = setup_logging()

_metrics_counts: Counter[str] = Counter()


def record_http_metric(method: str, path: str, status_code: int) -> None:
    """Increment request, error, and route counters for operational observability."""
    _metrics_counts["http_requests_total"] += 1
    if status_code >= 500:
        _metrics_counts["http_errors_5xx_total"] += 1
    elif status_code >= 400:
        _metrics_counts["http_errors_4xx_total"] += 1
    _metrics_counts[f"http_status_{status_code}"] += 1


def record_verdict_metric(classification: str) -> None:
    """Increment deterministic classification counters for verification monitoring."""
    _metrics_counts["verifications_total"] += 1
    _metrics_counts[f"verdict_{classification.lower()}"] += 1


def get_runtime_metrics() -> dict[str, int]:
    """Return a snapshot of accumulated HTTP and verification counters."""
    return dict(_metrics_counts)


@contextmanager
def log_stage_latency(stage_name: str) -> Generator[None, None, None]:
    """Context manager to measure and log execution latency (in ms) for pipeline stages."""
    start_time = time.perf_counter()
    try:
        yield
    finally:
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logger.info("Stage [%s] completed in %.2f ms", stage_name, elapsed_ms)
