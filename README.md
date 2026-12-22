# FlareGuard (ThermoVerify AI + MCP)

**Deterministic-first satellite thermal hotspot verification engine, citation-grounded NDMA RAG SOP copilot, and Model Context Protocol (MCP) server.**

FlareGuard eliminates false-positive industrial fire alerts by separating routine, permitted refinery flares and non-industrial wildfires from genuine industrial thermal anomalies before dispatch—pairing deterministic geospatial and statistical rules with an anti-hallucination NDMA Standard Operating Procedure (SOP) copilot.

---

## Core Architecture

1. **Stage 1 — Geodesic Spatial Attribution (`app/engine/spatial.py`)**
   * Evaluates incoming WGS84 coordinates against registered industrial facility polygons (`Shapely`) with a configurable `500 m` safety buffer (`SAFETY_BUFFER_METERS`).
   * Pre-filters candidate facilities via a `±0.50°` SQL bounding box (`app/engine/pipeline.py`) before polygon distance checks.
2. **Stage 2 — Temporal Persistence & MAD Anomaly Detection (`app/engine/persistence.py`)**
   * Clusters detections within `1.5 km` over a rolling `21-day` lookback window using Haversine DBSCAN (`scikit-learn`) and computes Fire Radiative Power (FRP) deviation via Median Absolute Deviation (MAD) Modified Z-Score (`z > 3.5`).
3. **Stage 3 — Deterministic Rule Classifier (`app/engine/classifier.py`)**
   * Emits auditable verdicts (`CONFIRMED_INDUSTRIAL_ANOMALY`, `BUFFER_ZONE_WATCH`, `ROUTINE_INDUSTRIAL_FLARE`, `NON_INDUSTRIAL_WILDFIRE_OR_NOISE`, `UNVERIFIED_LOW_CONFIDENCE`) with explicit rule IDs and human-readable rationales.
4. **Citation-Grounded NDMA RAG Copilot (`app/rag/`)**
   * Hybrid Dense Vector + BM25 Reciprocal Rank Fusion (RRF) retriever over page-indexed NDMA/OISD emergency SOPs (`data/sops/`).
   * Enforces an abstention guardrail (`min_bm25_threshold = 0.25`) whenever regulatory context is insufficient, and synthesizes inline `[DOC-ID, Page X]` directives via Groq (`llama-3.3-70b-versatile`) with a deterministic extractive fallback when `GROQ_API_KEY` is unset.
5. **Authenticated MCP Server (`mcp_server/server.py`) & Operator Console (`app/ui/`)**
   * Exposes `verify_hotspot` (authenticated via `FLAREGUARD_MCP_TOKEN`), `check_osm_facility`, `get_persistence_history`, and `retrieve_emergency_sop` over FastMCP.
   * Serves a single-page tactical operator console at `GET /dashboard` using external static assets (`/ui/static/dashboard.js` and `/ui/static/dashboard.css`) under a strict Content Security Policy with zero `'unsafe-inline'` directives.

---

## Security & Observability Controls

* **Durable JWT Revocation (`POST /auth/logout`):** Every access token includes a unique `jti` claim. Logging out persists the `jti` in the `revoked_tokens` table until expiration so revoked tokens stay blocked across process restarts.
* **Strict Payload & Input Guardrails:** Enforces a `1 MiB` streaming/chunked body ceiling (`HTTP 413`), whitespace-free WGS84 bounding-box validation, bounded LRU caching (`64` entries, `5-minute` TTL) for NASA FIRMS, and API key redaction in logs/errors.
* **Structured Telemetry & Retention:** Emits single-line JSON request logs with `X-Request-ID` correlation, exposes `GET /metrics` for authenticated HTTP/verdict counters, and provides `python -m data.retention --days 90 --dry-run` for scheduled data pruning.

---

## Quick Start (Local Development)

### 1. Create Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure `.env`
Copy `.env.example` to `.env` and populate your secrets:
```bash
cp .env.example .env
```
Generate a cryptographic `JWT_SECRET_KEY` and `OPERATOR_PASSWORD_HASH`:
```bash
python -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_hex(32))"
python -c "import bcrypt; print('OPERATOR_PASSWORD_HASH=' + bcrypt.hashpw(b'ChangeMeStrongPass!2026', bcrypt.gensalt()).decode())"
```

### 3. Run Migrations, Seed Baseline Facilities & Start Server
```bash
alembic upgrade head
python -m data.seed
uvicorn app.main:app --reload
```
* **Operator Console:** `http://127.0.0`
* **Interactive API Docs (dev mode):** `http://127.0.0`
* **Health & Metrics Probes:** `GET /health`, `GET /ready`, and `GET /metrics` (authenticated)

---

## Running with Docker Compose

```bash
docker compose up --build -d
```
Ensure `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, and `OPERATOR_PASSWORD_HASH` are set in your environment or `.env` file. Both `db` and `api` containers include built-in `HEALTHCHECK` probes.

---

## Verification & Quality Gates

```bash
ruff format --check .
ruff check .
bandit -ll -r app mcp_server data
pytest --cov=app --cov=mcp_server --cov-fail-under=90 -v
```
See [CONTRIBUTING.md](CONTRIBUTING.md) for development workflow and pull request guidelines.

---

## Known Scope & Operational Trade-offs

* **DEMO-ZONE & Synthetic Telemetry:** Seeded industrial polygons (`data/seed.py`) include 4 OSM-derived zones and 8 approximate `DEMO-ZONE` industrial polygons with synthetic historical flare baselines for demonstration and verification testing.
* **Planar Buffer Approximation:** Stage 1 safety buffer checks (`app/engine/spatial.py`) apply a local degree-to-meter scaling approximation (`111,320 m/deg * cos(lat)`), accurate to sub-meter tolerance within `500 m` buffers across Indian latitudes.
* **Single-Value Baseline Fallback:** When fewer than 2 historical baseline passes exist in the 21-day window (`app/engine/persistence.py`), FRP deviation falls back to a relative percentage delta against the facility's expected flare baseline.
* **Sequential Batch Ingestion:** `POST /api/v1/verify/batch` processes up to `100` hotspots sequentially within a single database transaction to preserve deterministic deduplication and historical window ordering.
* **Single-Process Login Rate Limiter:** Failed login rate limiting (`app/api/auth.py`) is tracked in process memory; use a shared store such as Redis before scaling beyond 1 worker replica.
