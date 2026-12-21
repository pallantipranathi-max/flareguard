# FlareGuard

FlareGuard is a deterministic verification service for satellite thermal hotspots. For each detection, it decides whether the heat is a confirmed industrial anomaly, routine gas flaring, a buffer-zone watch, low-confidence noise, or a non-industrial event. Confirmed anomalies receive emergency protocol guidance with page-level citations.

Industrial sites produce frequent thermal detections from routine flaring, pressure relief, and process heat. Treating every detection as an alert creates alarm fatigue and hides the cases that matter. FlareGuard tests each detection against explicit, auditable rules, and records the rule that produced every verdict.

> **Status:** engineering prototype built for the SIH26162 problem statement. It is not an operational early-warning system and must not be the sole basis for emergency response.

## Contents

- [Authorship and attribution](#authorship-and-attribution)
- [Problem formulation](#problem-formulation)
- [How a verdict is produced](#how-a-verdict-is-produced)
- [API overview](#api-overview)
- [Live NASA FIRMS ingestion](#live-nasa-firms-ingestion)
- [Protocol copilot](#protocol-copilot)
- [Dashboard](#dashboard)
- [MCP server](#mcp-server)
- [Quick start](#quick-start)
- [Docker Compose](#docker-compose)
- [Configuration reference](#configuration-reference)
- [Security model](#security-model)
- [Data and its status](#data-and-its-status)
- [Testing and quality](#testing-and-quality)
- [Known limitations](#known-limitations)
- [Repository layout](#repository-layout)
- [Contributing and license](#contributing-and-license)

## Authorship and attribution

The system architecture, the SIH26162 problem formulation (industrial thermal anomaly false-positive suppression), the deterministic classification rules and their thresholds, the 12-facility Indian industrial geospatial dataset (`data/osm_facilities.json`), and the NDMA-based emergency protocol corpus (`data/sops/`) were designed and curated by the repository author, [@pallantipranathi-max](https://github.com/pallantipranathi-max).

AI pair-programming assistance was used for FastAPI and SQLAlchemy boilerplate, test expansion, security hardening, and UI styling. Every change was reviewed, run against the test suite, and checked at runtime before it was merged. The commit history records each change separately.

The protocol corpus is a reference set modelled on NDMA emergency guidance. It is not an official NDMA publication and must be checked against the original documents before any operational use.

## Problem formulation

Satellite thermal sensors record high-temperature pixels around the clock. Industrial sites produce many of them through routine flaring, pressure relief, and process heat. FlareGuard treats each detection as a hypothesis to test against four independent pieces of evidence:

1. **Spatial attribution.** Is the detection inside, or near, a known facility boundary?
2. **Temporal persistence.** Does the same site show repeated detections across a 21-day window?
3. **Magnitude.** Is the fire radiative power (FRP) high relative to the facility's own baseline?
4. **Data quality.** Is the detection confident enough to act on?

The verdict follows from those tests through explicit rules. The classification path contains no learned model.

## How a verdict is produced

Each detection passes through these stages in order:

| Stage | Module | What it does |
|---|---|---|
| 1. Deduplication | `app/engine/pipeline.py` | A detection with the same satellite, time, and coordinates as an existing record reuses that record. Repeat submissions return the same hotspot ID. |
| 2. Spatial match | `app/engine/spatial.py` | Attributes the hotspot to a facility polygon using boundary-inclusive containment. Computes the distance to the nearest boundary. |
| 3. Persistence | `app/engine/persistence.py` | Clusters the 21-day history with DBSCAN (Haversine metric, 1.5 km, minimum 2 samples) and computes a MAD-based z-score for FRP against the facility baseline. |
| 4. Classification | `app/engine/classifier.py` | Applies the rules below in order. The first match decides the verdict, and the rule ID is stored with the result. |
| 5. Protocol lookup | `app/rag/` | Runs only for confirmed anomalies. Returns protocol excerpts with page citations. |

### Classification rules

| Rule | Verdict | Condition (summary) |
|---|---|---|
| `RULE_00_LOW_CONFIDENCE_NOISE` | `UNVERIFIED_LOW_CONFIDENCE` | Detection confidence is below the minimum threshold (default 30). |
| `RULE_04_OUTSIDE_INDUSTRIAL_ZONE` | `NON_INDUSTRIAL_WILDFIRE_OR_NOISE` | No facility within the safety buffer. |
| `RULE_01_FACILITY_THERMAL_ANOMALY` | `CONFIRMED_INDUSTRIAL_ANOMALY` | Inside a facility polygon with a high-energy or extreme cluster spike: MAD z-score ≥ 2.5 with FRP ≥ 80 MW, or z-score ≥ 3.5. |
| `RULE_02_ROUTINE_GAS_FLARE` | `ROUTINE_INDUSTRIAL_FLARE` | Persistent but ordinary activity: persistence ratio ≥ 0.30 over the window. |
| `RULE_03_BUFFER_PROXIMITY_WATCH` | `BUFFER_ZONE_WATCH` | Within the safety buffer but not confirmed. |

Thresholds are defined in `app/core/config.py` and `app/engine/classifier.py`. A change to a threshold can change verdicts, so threshold changes are reviewed decisions (see [CONTRIBUTING.md](CONTRIBUTING.md)).

## API overview

All `/api/v1/*` routes require a bearer token from `POST /auth/token`.

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /health` | Public | Liveness |
| `GET /ready` | Public | Readiness, including a database check |
| `POST /auth/token` | Public | Operator sign-in. Returns a bearer token. |
| `GET /auth/me` | Token | Identity of the current operator |
| `POST /api/v1/verify` | Token | Verify one detection |
| `POST /api/v1/verify/batch` | Token | Verify up to 100 detections |
| `POST /api/v1/ingest/firms` | Token | Ingest a NASA FIRMS CSV, or run a live FIRMS area query (up to 100 rows) |
| `GET /api/v1/hotspots` | Token | Recent verification events |
| `GET /api/v1/facilities` | Token | Facilities as GeoJSON, filtered by bounding box |
| `GET /api/v1/stats` | Token | Summary counts and suppression rate |
| `POST /api/v1/sop/query` | Token | Protocol question with citations |
| `GET /dashboard` | Public page | Operator console. Data is loaded only after sign-in. |

Interactive API documentation is available in development only. It is disabled when `ENVIRONMENT` is not `development`.

## Live NASA FIRMS ingestion

`POST /api/v1/ingest/firms` accepts two sources:

- **A raw NASA FIRMS CSV**, supplied as text in the request body.
- **A live NASA FIRMS area query** for the `VIIRS_SNPP_NRT` product, when `NASA_FIRMS_MAP_KEY` is set. Results are cached for 5 minutes per bounding box and day. The cache holds at most 64 entries and evicts the least recently used.

A bounding box is four WGS84 coordinates, `min_lon,min_lat,max_lon,max_lat`. The minimum must be less than the maximum, and values must stay within the valid longitude and latitude ranges. Spaces are not accepted.

Each request accepts at most 100 rows. A larger payload is rejected with a clear error. It is never truncated silently.

Offline runs and CI use the deterministic sample file `data/firms_sample.csv`. Those rows are fixtures, not live satellite measurements.

## Protocol copilot

`POST /api/v1/sop/query` returns protocol guidance with `[Document ID, Page X]` citations.

- **When `GROQ_API_KEY` is set:** the request goes to Groq's OpenAI-compatible `chat/completions` endpoint, using `llama-3.3-70b-versatile` by default (configurable with `GROQ_MODEL`). The prompt requires every claim to be cited to a retrieved page.
- **When no key is set:** the service returns a deterministic retrieval-only answer. The response names the engine used, so the mode is always visible.

The copilot answers only from the protocol corpus. It is not a general chatbot. The live Groq path is covered by tests that use a mock transport. Run one live query before relying on it.

## Dashboard

Start the server and open `http://localhost:8000/dashboard`.

The console is laid out in priority order. The verdict comes first and shows the classification, its rule, the facility, the boundary distance, persistence, the z-score, and the reasoning. The map comes second, with facility polygons and the hotspot. The protocol copilot is third.

The page does not sign in automatically, so no password is shipped with it. Enter the operator username and password from your `.env`. The token is kept in memory only.

<!-- Screenshot: add a capture of the verdict and map views here. -->

## MCP server

The MCP server exposes four tools to a local MCP client:

| Tool | Purpose | Writes to database |
|---|---|---|
| `check_osm_facility` | Attribute a coordinate to a facility | No |
| `get_persistence_history` | Persistence history for a facility | No |
| `retrieve_emergency_sop` | Protocol excerpts with citations | No |
| `verify_hotspot` | Run the full verification pipeline | **Yes** |

Run the server locally:

```bash
python -m mcp_server.server
```

The server uses the `stdio` transport and is intended for a trusted workstation. `verify_hotspot` writes records and is not authenticated, by design, under the stdio trust boundary. Do not expose the stdio transport to untrusted clients. A Claude Desktop example is in `mcp_server/claude_desktop_config.example.json`.

## Quick start

### Requirements

- Python 3.12
- Git

### Local Python

```bash
git clone https://github.com/pallantipranathi-max/flareguard.git
cd flareguard

python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # Windows: Copy-Item .env.example .env
```

Edit `.env` (see [Configuration reference](#configuration-reference)). For local development you need only the operator username and password hash. Then run:

```bash
alembic upgrade head
python -m data.seed
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000/dashboard`.

To check the install:

```bash
pytest -q
curl -s http://localhost:8000/health
curl -s http://localhost:8000/ready
```

## Docker Compose

Compose runs the API and PostgreSQL together. It refuses to start unless the required secrets are set in `.env`: `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `OPERATOR_USERNAME`, and `OPERATOR_PASSWORD_HASH`.

```bash
cp .env.example .env                 # set the required secrets
docker compose up --build
```

The container runs as a non-root user, applies migrations and seed data at start, and serves on port 8000. PostgreSQL is not published to the host. Compose sets `ENVIRONMENT=production`, so the JWT secret must be at least 32 characters.

## Configuration reference

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `ENVIRONMENT` | Yes | `development` | `development` enables local conveniences. Any other value enforces production checks, including the JWT secret. |
| `JWT_SECRET_KEY` | Outside development | Development placeholder | Signs tokens. At least 32 characters. Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `60` | Token lifetime. |
| `OPERATOR_USERNAME` | For sign-in | Empty | The single operator account. Empty means sign-in is refused. |
| `OPERATOR_PASSWORD_HASH` | For sign-in | Empty | Bcrypt hash of the operator password. Generate with the command in `.env.example`. |
| `DATABASE_URL` | No | `sqlite:///./flareguard.db` | SQLAlchemy URL. Compose sets PostgreSQL. |
| `NASA_FIRMS_MAP_KEY` | For live FIRMS | Empty | Enables live area queries. CSV ingestion works without it. |
| `GROQ_API_KEY` | For live copilot | Empty | Enables Groq answers. `LLM_API_KEY` is accepted as a fallback name. |
| `GROQ_MODEL` | No | `llama-3.3-70b-versatile` | Groq model name. |
| `CORS_ORIGINS` | No | Localhost origins | JSON list of browser origins allowed to call the API. |
| `FORWARDED_ALLOW_IPS` | Behind a proxy | `127.0.0.1` | Proxy address or subnet whose forwarded headers are trusted. Never `*`. |
| `POSTGRES_PASSWORD` | Compose | Empty | Database password for Compose. |

## Security model

- **Authentication:** a single operator account. The password is stored only as a bcrypt hash, compared in constant time for the username. Login fails closed when no operator is configured.
- **Authorization:** every `/api/v1/*` route requires a bearer JWT (HS256). Tokens must carry `sub` and `exp`. Tokens expire after 60 minutes.
- **Login rate limiting:** after 10 failed attempts from one IP address within 60 seconds, further attempts return 429. Successful logins are not counted. The counter is held in process memory, so it suits a single instance.
- **Secrets:** no secret is committed. Production refuses to start with the development JWT secret or a secret shorter than 32 characters.
- **Transport and headers:** CORS allows only configured origins, with credentials disabled. Responses include HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, and a Content-Security-Policy. API documentation is disabled outside development.
- **Input limits:** request bodies are capped at 1 MiB, including chunked uploads, and return 413. Batch and ingest payloads are capped at 100 rows. Bounding boxes are validated strictly.
- **Containers:** the image runs as a non-root user. PostgreSQL is not published to the host.
- **Supply chain:** CI runs `bandit` and `pip-audit`. The dependency set is pinned in `requirements.txt`.

## Data and its status

| Dataset | File | Status |
|---|---|---|
| Industrial facilities | `data/osm_facilities.json` | 4 facilities with OSM-derived IDs (`OSM-*`), plus 8 approximate bounding polygons (`DEMO-ZONE-*`). The `DEMO-ZONE` polygons are approximations for demonstration and testing. They are not survey boundaries. |
| Satellite telemetry | `data/firms_sample.csv` | Deterministic synthetic fixtures for offline runs and CI. Not live measurements. |
| Protocol corpus | `data/sops/` | Reference excerpts modelled on NDMA emergency guidance. Not an official publication. Check any protocol against the source document before operational use. |

`data/README.md` records the same status for each file.

## Testing and quality

```bash
ruff check .
ruff format --check .
pytest --cov=app --cov=mcp_server --cov-report=term-missing
bandit -ll -r app mcp_server
pip-audit -r requirements.txt
```

The suite has 69 tests and about 95% line coverage. CI runs lint, format checks, Bandit, pip-audit, and the tests with a 90% coverage gate. Dashboard tests check the served page's contract: sign-in, the bearer token on every API call, the element IDs the script depends on, layout order, escaping, and the palette. They do not run the JavaScript in a browser.

## Known limitations

These limitations are recorded so that they are visible.

- **The rate limiter is per process.** Replicas or workers each keep their own counter. Use one replica, or move the counter to shared storage before scaling out.
- **Behind a reverse proxy, set `FORWARDED_ALLOW_IPS`** to the proxy's address. Otherwise every user shares the proxy's IP, and one attacker can lock out all operators for a minute.
- **There is no token revocation or logout.** A token remains valid until it expires, up to 60 minutes.
- **`verify_hotspot` in the MCP server writes without authentication**, under the stdio trust boundary.
- **The dashboard uses one inline script**, so the Content-Security-Policy allows `'unsafe-inline'` scripts.
- **There is no data retention.** Hotspot and verification records accumulate. A retention window and purge job are planned.
- **Observability is partial.** Probes and request IDs are in place. Structured logs and metrics are not.
- **Spatial distance is approximate.** The nearest-boundary search runs in raw degrees, and the final distance is geodesic.
- **Clustering uses single-linkage DBSCAN**, which can chain distant detections over the 21-day window. This is a recorded design decision.
- **Facilities with a single historical value** receive a percentage deviation rather than a true MAD z-score.
- **The copilot's abstention threshold** has not been calibrated against a validation set.
- **The protocol corpus contains one document.**
- **Live Groq and live NASA FIRMS** calls depend on those services and on configured keys. Confirm both before relying on them.

## Repository layout

```
app/
  api/        HTTP routes: auth, verification, RAG, health, dashboard
  core/       Configuration, security, rate limiting, logging, exceptions
  db/         SQLAlchemy models and session management
  engine/     Spatial attribution, persistence, classification, pipeline
  rag/        Chunking, hybrid retrieval, copilot
  schemas/    Pydantic request and response models
  services/   NASA FIRMS client
  ui/         Dashboard template and route
mcp_server/   MCP tools over stdio
data/         Facilities, FIRMS sample telemetry, protocol corpus, seed script
alembic/      Database migrations
tests/        Unit, API, and dashboard contract tests
```

## Contributing and license

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

Licensed under the MIT License. See [LICENSE](LICENSE).