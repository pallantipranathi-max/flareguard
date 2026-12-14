# FlareGuard — ThermoVerify AI + MCP (SIH26162)

> **Deterministic-first satellite thermal hotspot verification engine, citation-grounded NDMA RAG SOP copilot, and Model Context Protocol (MCP) server.**

## Overview

Satellite feeds such as **NASA FIRMS** detect thousands of thermal anomalies every day, but raw telemetry cannot distinguish routine industrial heat (refinery gas flares, cement kilns, thermal power plants) from genuine emergencies (industrial explosions, chemical plant fires, or illegal forest/biomass burns).

**FlareGuard (ThermoVerify AI)** eliminates alert fatigue for disaster-response agencies (**NDMA / NTRO**) using a 4-stage verification pipeline:

1. **Stage 1 — Spatial Context Attribution (`Shapely` + `PyProj` + `OpenStreetMap`):** Evaluates satellite coordinates against registered Indian industrial facility polygons and geodesic 500m safety buffers.
2. **Stage 2 — Temporal Persistence & Anomaly Detection (`DBSCAN` + `MAD`):** Analyzes 21-day rolling telemetry to separate chronic routine flares from sudden abnormal Fire Radiative Power (FRP) spikes.
3. **Stage 3 — Deterministic Rule Classifier:** Auditable multi-class classification (`CRITICAL_INDUSTRIAL_FIRE`, `ROUTINE_PERSISTENT_FLARE`, `WILDFIRE_OR_BIOMASS_BURN`, `UNVERIFIED_LOW_CONFIDENCE`).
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
