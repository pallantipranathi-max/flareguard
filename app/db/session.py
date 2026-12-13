"""
SQLAlchemy database engine and session lifecycle management for FlareGuard.

Supports SQLite for rapid local development/CI and PostgreSQL in production via DATABASE_URL.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

# SQLite requires check_same_thread=False when shared across FastAPI worker threads
connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy database session per request and close it cleanly."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
