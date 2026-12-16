# FlareGuard — ThermoVerify AI + MCP (SIH26162)

> **Deterministic-first satellite thermal hotspot verification engine, citation-grounded NDMA RAG SOP copilot, and Model Context Protocol (MCP) server.**

## Overview

Satellite feeds such as **NASA FIRMS** detect thousands of thermal anomalies every day, but raw telemetry cannot distinguish routine industrial heat (refinery gas flares, cement kilns, thermal power plants) from genuine emergencies (industrial explosions, chemical plant fires, or illegal forest/biomass burns).

**FlareGuard (ThermoVerify AI)** eliminates alert fatigue for disaster-response agencies (**NDMA / NTRO**) using a 4-stage verification pipeline:

1. **Stage 1 — Spatial Context Attribution (`Shapely` + `PyProj` + `OpenStreetMap`):** Evaluates satellite coordinates against registered Indian industrial facility polygons and geodesic 500m safety buffers.
2. **Stage 2 — Temporal Persistence & Anomaly Detection (`DBSCAN` + `MAD`):** Analyzes 21-day rolling telemetry to separate chronic routine flares from sudden abnormal Fire Radiative Power (FRP) spikes.
3. **Stage 3 — Deterministic Rule Classifier:** Auditable 4-class classification (`CONFIRMED_INDUSTRIAL_ANOMALY`, `ROUTINE_INDUSTRIAL_FLARE`, `BUFFER_ZONE_WATCH`, `NON_INDUSTRIAL_WILDFIRE_OR_NOISE`) with automatic false-alarm suppression.
4. **Stage 4 — Citation-Grounded RAG SOP Copilot & MCP Server (`ChromaDB` + `BM25` + `FastMCP`):** Retrieves page-cited NDMA emergency protocols with anti-hallucination guardrails and exposes verification tools over MCP.

## Quickstart (Local Development)

```bash
# 1. Clone and activate virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Mac/Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment variables
cp .env.example .env

# 4. Run the FastAPI server
uvicorn app.main:app --reload
```

Open **`http://127.0.0`** for interactive Swagger API documentation.

## Running Tests & Linter

```bash
pytest
ruff check .
```

## Database & Telemetry Ingestion

FlareGuard uses **SQLAlchemy 2.0** and **Alembic** to persist registered industrial boundaries, satellite thermal detections, and deterministic verification audit records:

- **`facilities`**: OpenStreetMap (OSM) WKT industrial polygons and baseline expected flare FRP thresholds.
- **`thermal_hotspots`**: NASA FIRMS satellite detections indexed by `(latitude, longitude, acquired_at)` for fast 21-day rolling window queries.
- **`verification_events`**: One-to-one auditable classification records storing spatial buffer distance, persistence ratio, FRP Z-score, and triggered rule IDs.

### Setup & Seeding Commands

```bash
# Apply Alembic database migrations
alembic upgrade head

# Seed curated Indian OSM industrial polygons and NASA FIRMS sample telemetry (idempotent)
python -m data.seed

# Run database and ingestion test suite
pytest
```

## 3-Stage Deterministic Verification Funnel

FlareGuard filters raw satellite thermal hotspots (`app/engine/`) through three auditable, deterministic stages before invoking LLM synthesis:

1. **Stage 1 — Geodesic Spatial Context Attribution (`app/engine/spatial.py`)**
   - Uses `Shapely` (`Polygon` / `MultiPolygon`) and `PyProj` (`Geod(ellps="WGS84")`) to compute exact geodesic distances in meters from curated OpenStreetMap industrial facility boundaries (`500m` safety buffer).
2. **Stage 2 — 21-Day Temporal Persistence & MAD Anomaly Scoring (`app/engine/persistence.py`)**
   - Clusters detections over a rolling 21-day lookback window using `scikit-learn` `DBSCAN` (`metric="haversine"`, `eps=1.5 km`) and computes an outlier-resistant **Median Absolute Deviation (MAD) Modified Z-Score** (`0.6745 * (FRP - median) / MAD`) to detect sudden thermal spikes even inside active gas-flaring refineries.
3. **Stage 3 — Deterministic 4-Class Rule Engine (`app/engine/classifier.py`)**
   - Maps spatial and temporal metrics into four auditable operational verdicts (`CONFIRMED_INDUSTRIAL_ANOMALY`, `ROUTINE_INDUSTRIAL_FLARE`, `BUFFER_ZONE_WATCH`, `NON_INDUSTRIAL_WILDFIRE_OR_NOISE`) with explicit rule IDs (`RULE_01`–`RULE_04`) and automatic false-alarm suppression.
