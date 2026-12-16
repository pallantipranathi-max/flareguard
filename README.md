# FlareGuard — ThermoVerify AI + MCP

> **Deterministic-first satellite thermal hotspot verification engine, citation-grounded NDMA emergency SOP copilot, and Model Context Protocol (MCP) server.**

[![CI](https://github.com)](https://github.com)
[![License: MIT](https://shields.io)](LICENSE)
[![Python 3.12+](https://shields.io)](https://python.org)
[![Test Coverage](https://shields.io)](#running-tests--linter)

## Overview

Satellite thermal feeds such as **NASA FIRMS (VIIRS / MODIS)** detect thousands of heat anomalies daily, but raw telemetry cannot distinguish routine industrial heat (refinery gas flares, thermal power plants) from genuine emergencies (chemical reactor fires, storage tank explosions, or forest burns).

**FlareGuard** filters raw satellite detections through a **4-stage verification and response pipeline** before generating emergency responder guidance:

```mermaid
flowchart LR
    A[NASA FIRMS VIIRS/MODIS Feed] --> B[Stage 1: WGS84 Geodesic Polygon & 500m Buffer]
    B --> C[Stage 2: 21-Day Haversine DBSCAN & MAD Z-Score]
    C --> D[Stage 3: Deterministic 4-Class Rule Engine]
    D -->|Routine Flare / Non-Industrial Burn| E[Alert Suppressed & Audit Logged]
    D -->|Confirmed Industrial Anomaly| F[Stage 4: ChromaDB + BM25 Hybrid NDMA SOP Copilot]
    F --> G[REST API, GIS Console & MCP Server]
```

## Architecture & Pipeline Stages

1. **Stage 1 — Geodesic Spatial Context Attribution (`app/engine/spatial.py`):**
   - Evaluates satellite coordinates (`Shapely` `Polygon` / `MultiPolygon`) against registered Indian industrial boundaries using `PyProj` `Geod(ellps="WGS84")` to compute exact surface distances in meters and `500m` safety buffer membership.
2. **Stage 2 — 21-Day Temporal Persistence & Anomaly Scoring (`app/engine/persistence.py`):**
   - Clusters historical detections over a rolling 21-day lookback window using `scikit-learn` `DBSCAN` (`metric="haversine"`, `eps=1.5 km`) across distinct calendar dates and computes an outlier-resistant **Median Absolute Deviation (MAD) Modified Z-Score** (`0.6745 * (FRP - median) / MAD`).
3. **Stage 3 — Deterministic 4-Class Rule Engine (`app/engine/classifier.py` & `app/engine/pipeline.py`):**
   - Maps spatial and statistical metrics into four auditable operational verdicts (`CONFIRMED_INDUSTRIAL_ANOMALY`, `ROUTINE_INDUSTRIAL_FLARE`, `BUFFER_ZONE_WATCH`, `NON_INDUSTRIAL_WILDFIRE_OR_NOISE`) with explicit rule IDs (`RULE_01`–`RULE_04`) and automatic false-alarm suppression.
4. **Stage 4 — Citation-Grounded Hybrid RAG Copilot & MCP Server (`app/rag/` & `mcp_server/`):**
   - Combines dense vector search (`ChromaDB`) with sparse lexical retrieval (`BM25Okapi`) via **Reciprocal Rank Fusion (RRF)** over page-delimited Indian **NDMA** emergency SOPs, enforcing a strict anti-hallucination abstention guardrail and exposing tools over **Model Context Protocol (`MCPServer`)**.

## Quickstart (Local Development)

### 1. Clone & Set Up Virtual Environment

```powershell
git clone https://github.com
cd flareguard
python -m venv .venv
.venv\Scripts\activate      # Windows PowerShell
# source .venv/bin/activate # macOS / Linux
```

### 2. Install Dependencies & Configure Environment

> **Note:** `requirements.txt` pins exact runtime dependencies for reproducible builds and CI, while `pyproject.toml` configures developer tooling (`ruff` and `pytest`).

```powershell
pip install -r requirements.txt
copy .env.example .env      # Windows
# cp .env.example .env      # macOS / Linux
```

### 3. Apply Migrations & Seed Industrial Reference Data

```powershell
alembic upgrade head
python -m data.seed
```

### 4. Start the FastAPI Server

```powershell
uvicorn app.main:app --reload
```

- **GIS Command Console:** `http://127.0.0`
- **Interactive Swagger API Docs:** `http://127.0.0`
- **Health Check:** `http://127.0.0`

## Core API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service liveness and version probe |
| `POST` | `/api/v1/auth/token` | Issue JWT bearer access token |
| `POST` | `/api/v1/verify` | Verify a single thermal hotspot (Stages 1–3) + optional NDMA SOP guidance |
| `POST` | `/api/v1/verify/batch` | Batch verify up to 100 thermal hotspots |
| `GET` | `/api/v1/hotspots` | List verified thermal events with classification and suppression filters |
| `GET` | `/api/v1/facilities` | Return registered industrial facility boundaries as RFC 7946 `GeoJSON` |
| `GET` | `/api/v1/stats` | Live operational KPIs and false-positive suppression rate |
| `POST` | `/api/v1/sop/query` | Query citation-grounded NDMA emergency SOPs with abstention guardrail |
| `GET` | `/dashboard` | Interactive Leaflet GIS map and operator console |

## Model Context Protocol (MCP) Server

FlareGuard includes an MCP server (`mcp_server/server.py`) built with the official Python MCP SDK (`MCPServer`) for integration with MCP-compatible clients (see `mcp_server/claude_desktop_config.example.json`):

```powershell
python -m mcp_server.server
```

- **Tools:** `verify_hotspot`, `check_osm_facility`, `get_persistence_history`, `retrieve_emergency_sop`
- **Resource:** `flareguard://stats/summary`

## Docker Compose Deployment

```powershell
docker compose up --build
```

Starts **PostgreSQL 16** and the **FlareGuard FastAPI** container (`http://127.0.0.1:8000`), automatically applying Alembic migrations and seeding initial reference data on boot.

## Running Tests & Linter

```powershell
pytest --cov=app --cov=mcp_server -v
ruff check .
ruff format --check .
```

- **Current Suite:** `36 passed` across unit, integration, API, RAG, UI, and MCP test modules (`93%` statement coverage).

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.
