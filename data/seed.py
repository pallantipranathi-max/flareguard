"""
Idempotent database seeding script for FlareGuard (ThermoVerify AI).

Loads curated OpenStreetMap industrial polygons and NASA FIRMS historical/anomaly
telemetry into the configured SQLAlchemy database without creating duplicates.
"""

import csv
import json
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.logging import logger
from app.db.models import Facility, ThermalHotspot
from app.db.session import SessionLocal

DATA_DIR = Path(__file__).resolve().parent


def seed_facilities(db: Session, json_path: Path) -> int:
    """Insert registered OSM industrial facilities if not already present."""
    records = json.loads(json_path.read_text(encoding="utf-8"))
    inserted = 0

    for item in records:
        if db.get(Facility, item["id"]) is None:
            db.add(Facility(**item))
            inserted += 1

    return inserted


def seed_hotspots(db: Session, csv_path: Path) -> int:
    """Insert curated NASA FIRMS thermal hotspot telemetry if not already present."""
    inserted = 0

    with csv_path.open(mode="r", encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        for row in reader:
            if db.get(ThermalHotspot, row["id"]) is None:
                hotspot = ThermalHotspot(
                    id=row["id"],
                    latitude=float(row["latitude"]),
                    longitude=float(row["longitude"]),
                    frp_mw=float(row["frp_mw"]),
                    brightness_k=float(row["brightness_k"]),
                    confidence=int(row["confidence"]),
                    satellite=row["satellite"],
                    acquired_at=datetime.fromisoformat(row["acquired_at"]),
                )
                db.add(hotspot)
                inserted += 1

    return inserted


def run_seed() -> None:
    """Execute full idempotent database seed for facilities and thermal hotspots."""
    db = SessionLocal()
    try:
        facilities_added = seed_facilities(db, DATA_DIR / "osm_facilities.json")
        hotspots_added = seed_hotspots(db, DATA_DIR / "firms_sample.csv")
        db.commit()
        logger.info(
            "Database seed complete: %d facilities added, %d hotspots added.",
            facilities_added,
            hotspots_added,
        )
    finally:
        db.close()


if __name__ == "__main__":
    run_seed()
