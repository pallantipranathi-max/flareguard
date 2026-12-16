# FlareGuard — ThermoVerify AI + MCP (SIH26162)

> **Deterministic-first satellite thermal hotspot verification engine, citation-grounded NDMA RAG SOP copilot, interactive GIS command console, and Model Context Protocol (MCP) server.**

```mermaid
flowchart LR
    A[NASA FIRMS VIIRS/MODIS Feed] --> B[Stage 1: WGS84 Geodesic Polygon & 500m Buffer]
    B --> C[Stage 2: 21-Day Haversine DBSCAN & MAD Z-Score]
    C --> D[Stage 3: Deterministic 4-Class Rule Engine]
    D -->|Suppressed| E[Routine Flare / Non-Industrial Wildfire Log]
    D -->|Confirmed Anomaly| F[Stage 4A: ChromaDB + BM25 Hybrid NDMA SOP Copilot]
    F --> G[Leaflet GIS Dashboard & FastMCP Server]
```

## Key Capabilities & False-Positive Suppression Benchmarks

| Scenario | Location | FRP (MW) | 21d Persistence | MAD Z-Score | Deterministic Verdict | Alert Suppressed |
| :--- | :--- | :---: | :---: | :---: | :--- | :---: |
| **Sudden Chemical Plant Fire** | Patancheru IDA, Telangana | 172.0 | 0.05 | +4.20 | `CONFIRMED_INDUSTRIAL_ANOMALY` | **No (Alert + SOP)** |
| **Refinery Explosion Surge** | Jamnagar Refinery, Gujarat | 185.0 | 0.65 | +4.80 | `CONFIRMED_INDUSTRIAL_ANOMALY` | **No (Alert + SOP)** |
| **Routine Gas Flare Stack** | Visakhapatnam HPCL, AP | 46.5 | 0.65 | +0.30 | `ROUTINE_INDUSTRIAL_FLARE` | **Yes (Suppressed)** |
| **Forest / Biomass Burn** | Araku Valley, Eastern Ghats | 145.0 | 0.00 | 0.00 | `NON_INDUSTRIAL_WILDFIRE_OR_NOISE` | **Yes (Suppressed)** |

## Quickstart (Local Development)

```bash
# 1. Create and activate virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Mac/Linux

# 2. Install dependencies & configure environment
pip install -r requirements.txt
cp .env.example .env

# 3. Apply Alembic migrations & seed Indian OSM + FIRMS telemetry
alembic upgrade head
python -m data.seed

# 4. Run FastAPI server & open GIS Command Console
uvicorn app.main:app --reload
```

- **Interactive GIS Command Console:** `http://127.0.0`
- **Swagger / OpenAPI Docs:** `http://127.0.0`

## Model Context Protocol (`FastMCP`) Server

Run FlareGuard's MCP server (`python -m mcp_server.server`) or connect via `mcp_server/claude_desktop_config.example.json`:
- **Tools:** `verify_hotspot`, `check_osm_facility`, `get_persistence_history`, `retrieve_emergency_sop`
- **Resource:** `flareguard://stats/summary`

## Running Tests & Linter

```bash
pytest --cov=app --cov=mcp_server -v
ruff check .
```
