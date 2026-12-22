"""
Data retention purge CLI for FlareGuard historical thermal detections and events.

Usage:
    python -m data.retention --days 90 --dry-run
    python -m data.retention --days 90
"""

import argparse
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.db.models import ThermalHotspot, VerificationEvent
from app.db.session import SessionLocal

DEFAULT_RETENTION_DAYS = 90


def purge_expired_records(
    db: Session,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    dry_run: bool = False,
) -> dict[str, int | bool | str]:
    """Delete ThermalHotspot and VerificationEvent records older than retention_days."""
    if retention_days < 1:
        raise ValueError("retention_days must be at least 1.")

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    old_hotspot_ids = list(
        db.scalars(select(ThermalHotspot.id).where(ThermalHotspot.acquired_at < cutoff)).all()
    )
    events_count = (
        db.scalar(
            select(func.count(VerificationEvent.id)).where(
                VerificationEvent.hotspot_id.in_(old_hotspot_ids)
            )
        )
        or 0
        if old_hotspot_ids
        else 0
    )

    if not dry_run and old_hotspot_ids:
        db.execute(
            delete(VerificationEvent).where(VerificationEvent.hotspot_id.in_(old_hotspot_ids))
        )
        db.execute(delete(ThermalHotspot).where(ThermalHotspot.id.in_(old_hotspot_ids)))
        db.commit()

    summary: dict[str, int | bool | str] = {
        "dry_run": dry_run,
        "retention_days": retention_days,
        "cutoff_utc": cutoff.isoformat(),
        "hotspots_matched": len(old_hotspot_ids),
        "events_matched": int(events_count),
    }
    logger.info("Retention purge completed: %s", summary)
    return summary


def main() -> None:
    """Parse CLI flags and run the retention purge against the configured database."""
    parser = argparse.ArgumentParser(description="Purge expired FlareGuard telemetry records.")
    parser.add_argument("--days", type=int, default=DEFAULT_RETENTION_DAYS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    with SessionLocal() as db:
        result = purge_expired_records(db=db, retention_days=args.days, dry_run=args.dry_run)
        print(result)


if __name__ == "__main__":
    main()
