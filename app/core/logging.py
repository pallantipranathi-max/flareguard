"""
Structured logging configuration for ThermoVerify AI (FlareGuard).

Provides consistent timestamped logging across the FastAPI backend,
geospatial verification engine, RAG SOP copilot, and MCP server.
"""

import logging
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure root application logger with clean structured formatting."""
    logger = logging.getLogger("flareguard")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(level)
    return logger


logger = setup_logging()


@contextmanager
def log_stage_latency(stage_name: str) -> Generator[None, None, None]:
    """Context manager to measure and log execution latency (in ms) for pipeline stages."""
    start_time = time.perf_counter()
    try:
        yield
    finally:
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logger.info("Stage [%s] completed in %.2f ms", stage_name, elapsed_ms)
