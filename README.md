# FlareGuard

FlareGuard is a deterministic verification service for satellite thermal hotspots. For each detection it decides whether the heat is a confirmed industrial anomaly, routine gas flaring, a buffer-zone watch, low-confidence noise, or a non-industrial event. Confirmed anomalies receive emergency protocol guidance with page-level citations.

Industrial sites produce frequent thermal detections from routine flaring, pressure relief, and process heat. Treating every detection as an alert causes alarm fatigue and hides the cases that matter. FlareGuard tests each detection against explicit rules and records the rule behind every verdict.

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
- [Security and observability](#security-and-observability)
- [Data retention](#data-retention)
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

Satellite thermal sensors record high-temperature pixels around the clock. Industrial sites produce many of them through routine flaring, pressure relief, and process heat. FlareGuard treats each detection as a hypothesis to test against four independent kinds of evidence:

1. **Spatial attribution.** Is the detection inside, or near, a known facility boundary?
2. **Temporal persistence.** Does the same site show repeated detections across a 21-day window?
3. **Magnitude.** Is the fire radiative power (FRP) high relative to the facility's own baseline?
4. **Data quality.** Is the detection confident enough to act on?

The verdict follows from those tests through explicit rules. The classification path contains no learned model.

## How a verdict is produced

| Stage | Module | What it does |
|---|---|---|
| 1. Deduplication | `app/engine/pipeline.py` | A detection with the same satellite, time, and coordinates as an existing record reuses that record. Repeat submissions return the same hotspot ID. |
| 2. Spatial match | `app/engine/spatial.py` | Attributes the hotspot to a facility polygon using boundary-inclusive containment, and computes the distance to the nearest boundary. |
| 3. Persistence | `app/engine/persistence.py` | Clusters the 21-day history with DBSCAN (Haversine metric, 1.5 km, minimum 2 samples) and computes a MAD-based z-score for FRP against the facility baseline. |
| 4. Classification | `app/engine/classifier.py` | Applies the rules below in order. The first match decides the verdict, and its rule ID is stored with the result. |
| 5. Protocol lookup | `app/rag/` | Runs only for confirmed anomalies. Returns protocol excerpts with page citations. |

### Classification rules

| Rule | Verdict | Condition (summary) |
|---|---|---|
| `RULE_00_LOW_CONFIDENCE_NOISE` | `UNVERIFIED_LOW_CONFIDENCE` | Detection confidence is below the minimum threshold (default 30). |
| `RULE_04_OUTSIDE_INDUSTRIAL_ZONE` | `NON_INDUSTRIAL_WILDFIRE_OR_NOISE` | No facility within the 500 m safety buffer. |
| `RULE_01_FACILITY_THERMAL_ANOMALY` | `CONFIRMED_INDUSTRIAL_ANOMALY` | Inside a facility polygon with a high-energy or extreme cluster spike: MAD z-score ≥ 2.5 with FRP ≥ 80 MW, or z-score ≥ 3.5. |
| `RULE_02_ROUTINE_GAS_FLARE` | `ROUTINE_INDUSTRIAL_FLARE` | Persistent but ordinary activity: persistence ratio ≥ 0.30 over the window. |
| `RULE_03_BUFFER_PROXIMITY_WATCH` | `BUFFER_ZONE_WATCH` | Within the safety buffer but not confirmed. |

Thresholds are defined in `app/core/config.py` and `app/engine/classifier.py`. A threshold change can change verdicts, so it is a reviewed decision. See [CONTRIBUTING.md](CONTRIBUTING.md).

## API overview

All `/api/v1/*` routes, and `/metrics`, require a bearer token from `POST /auth/token`.

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /health` | Public | Liveness |
| `GET /ready` | Public | Readiness, including a database check |
| `POST /auth/token` | Public | Operator sign-in. Returns a bearer token. |
| `POST /auth/logout` | Token | Revokes the current token |
| `GET /auth/me` | Token | Identity of the current operator |
| `POST /api/v1/verify` | Token | Verify one detection |
| `POST /api/v1/verify/batch` | Token | Verify up to 100 detections |
| `POST /api/v1/ingest/firms` | Token | Ingest a NASA FIRMS CSV, or run a live FIRMS area query. Up to 100 rows. |
| `GET /api/v1/hotspots` | Token | Recent verification events |
| `GET /api/v1/facilities` | Token | Facilities as GeoJSON, filtered by bounding box |
| `GET /api/v1/stats` | Token | Summary counts and suppression rate |
| `POST /api/v1/sop/query` | Token | Protocol question with citations |
| `GET /metrics` | Token | In-process request and verdict counters |
| `GET /dashboard` | Public page | Operator console. Data loads only after sign-in. |

Interactive API documentation is available only in development. It is disabled when `ENVIRONMENT` is not `development`.

## Live NASA FIRMS ingestion

`POST /api/v1/ingest/firms` accepts two sources:

- **A raw NASA FIRMS CSV**, supplied as text in the request body.
- **A live NASA FIRMS area query** for the `VIIRS_SNPP_NRT` product, when `NASA_FIRMS_MAP_KEY` is set. Results are cached for 5 minutes per bounding box and day. The cache holds at most 64 entries and evicts the least recently used.

A bounding box is four WGS84 coordinates, `min_lon,min_lat,max_lon,max_lat`. The minimum must be less than the maximum, values must be within valid longitude and latitude ranges, and spaces are not accepted.

A request accepts at most 100 rows. A larger payload is rejected with a clear error, and rows are never dropped silently.

Offline runs and CI use the sample file `data/firms_sample.csv`. Those rows are deterministic fixtures, not live satellite measurements. The live FIRMS path has been tested only with mocks in this repository. Run one live request with your own key before relying on it.

## Protocol copilot

`POST /api/v1/sop/query` returns protocol guidance with `[Document ID, Page X]` citations.

- **When `GROQ_API_KEY` is set:** the request goes to Groq's OpenAI-compatible `chat/completions` endpoint, using `llama-3.3-70b-versatile` by default (set `GROQ_MODEL` to change it). The prompt requires each claim to cite a retrieved page.
- **When no key is set:** the service returns a deterministic retrieval-only answer. The response names the engine used, so the mode is always visible.

The copilot answers only from the protocol corpus. It is not a general chatbot. The live Groq path is covered by tests that use a mock transport. Run one live query before relying on it.

## Dashboard

Start the server and open `http://localhost:8000/dashboard`.

The console is laid out in priority order. The verdict comes first, with its classification, rule, facility, boundary distance, persistence, z-score, and reasoning. The map comes second, showing facility polygons and the hotspot. The protocol copilot comes third.

The page does not sign in automatically, so no password ships with it. Enter the operator username and password from your `.env`. The token is kept in memory only. Logout is available through the API (`POST /auth/logout`), but the dashboard does not yet have a sign-out button. The script is served from `/ui/static/dashboard.js` and the stylesheet from `/ui/static/dashboard.css`, under a Content Security Policy with no inline scripts or styles.

<!-- Screenshot: add a capture of the verdict and map views here. -->

## MCP server

The MCP server exposes four tools to a local MCP client:

| Tool | Purpose | Writes to the database |
|---|---|---|
| `check_osm_facility` | Attribute a coordinate to a facility | No |
| `get_persistence_history` | Persistence history for a facility | No |
| `retrieve_emergency_sop` | Protocol excerpts with citations | No |
| `verify_hotspot` | Run the full verification pipeline | **Yes. Requires a token.** |

Run the server locally:

```bash
python -m mcp_server.server
```

`verify_hotspot` requires an operator token. It reads `FLAREGUARD_MCP_TOKEN` from the server's environment, so the token does not have to pass through the MCP client. The server uses the `stdio` transport and is intended for a trusted workstation. Do not expose stdio to untrusted clients. A Claude Desktop example is in `mcp_server/claude_desktop_config.example.json`.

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

Edit `.env` (see the [configuration reference](#configuration-reference)). For local development you need only `OPERATOR_USERNAME` and `OPERATOR_PASSWORD_HASH`. Then run:

```bash
alembic upgrade head
python -m data.seed
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000/dashboard`.

To check the installation:

```bash
pytest -q
curl -s http://localhost:8000/health
curl -s http://localhost:8000/ready
```

## Docker Compose

Compose runs the API and PostgreSQL together. It refuses to start unless these variables are set in `.env`: `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, and `OPERATOR_PASSWORD_HASH`.

```bash
cp .env.example .env                 # set the required values
docker compose up --build
```

The container runs as a non-root user, applies migrations and seed data at start, and serves on port 8000. PostgreSQL is not published to the host. Compose sets `ENVIRONMENT=production`, so `JWT_SECRET_KEY` must be at least 32 characters.

## Configuration reference

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `ENVIRONMENT` | Yes | `development` | `development` enables local conveniences such as API documentation. Any other value enforces production checks, including the JWT secret. |
| `JWT_SECRET_KEY` | Outside development | Development placeholder | Signs tokens. At least 32 characters. Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `60` | Token lifetime. |
| `OPERATOR_USERNAME` | For sign-in | Empty | The operator account. Empty means sign-in is refused. |
| `OPERATOR_PASSWORD_HASH` | For sign-in | Empty | Bcrypt hash of the operator password. Generate it with the command in `.env.example`. |
| `DATABASE_URL` | No | `sqlite:///./flareguard.db` | SQLAlchemy URL. Compose sets PostgreSQL. |
| `NASA_FIRMS_MAP_KEY` | For live FIRMS | Empty | Enables live area queries. CSV ingestion works without it. |
| `GROQ_API_KEY` | For live copilot | Empty | Enables Groq answers. `LLM_API_KEY` is accepted as a fallback name. |
| `GROQ_MODEL` | No | `llama-3.3-70b-versatile` | Groq model name. |
| `CORS_ORIGINS` | No | Localhost origins | JSON list of browser origins allowed to call the API. |
| `FORWARDED_ALLOW_IPS` | Behind a proxy | `127.0.0.1` | Proxy address or subnet whose forwarded headers are trusted. Never `*`. |
| `FLAREGUARD_MCP_TOKEN` | For `verify_hotspot` | Empty | Operator token used by the MCP server. Set it in the MCP server's environment, not in `.env` files committed to the repository. |
| `POSTGRES_PASSWORD` | Compose | Empty | Database password for Compose. |

## Security and observability

- **Authentication.** A single operator account. The password is stored only as a bcrypt hash, and the username is compared in constant time. Login fails closed when no operator is configured.
- **Authorization.** Every `/api/v1/*` route and `/metrics` requires a bearer JWT (HS256). Tokens carry `sub`, `jti`, `iat`, and `exp`, and expire after 60 minutes by default.
- **Revocation.** `POST /auth/logout` stores the token's `jti` in the database until the token would have expired. A revoked token stays rejected after a restart.
- **Login rate limiting.** After 10 failed attempts from one IP address within 60 seconds, further attempts return 429. Successful logins are not counted. The counter is held in process memory. See [Known limitations](#known-limitations).
- **Transport and headers.** CORS allows only configured origins, with credentials disabled. Responses include HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `frame-ancestors 'none'`, and a Content Security Policy with no inline scripts or styles. API documentation is disabled outside development.
- **Input limits.** Request bodies are capped at 1 MiB, including chunked uploads, and return 413. Batch and ingest payloads are capped at 100 rows. Bounding boxes are validated strictly.
- **Secrets.** No secret is committed. Production refuses to start with the development JWT secret or a secret shorter than 32 characters.
- **Logs and metrics.** Each request is logged as one JSON line with its request ID, method, path, status, and duration. `/metrics` reports in-process counters for requests and verdicts.
- **Containers.** The image runs as a non-root user. PostgreSQL is not published to the host.
- **Supply chain.** CI runs Bandit and pip-audit on every change. Dependencies are pinned in `requirements.txt`.

## Data retention

Hotspot and verification records can be purged by age:

```bash
python -m data.retention --days 90 --dry-run   # report what would be removed
python -m data.retention --days 90             # remove records older than 90 days
```

Run the dry run first. Schedule the purge with cron or your platform's scheduler.

## Data and its status

| Dataset | File | Status |
|---|---|---|
| Industrial facilities | `data/osm_facilities.json` | 12 facilities: 4 with OSM-derived IDs (`OSM-*`) and 8 approximate bounding polygons (`DEMO-ZONE-*`). The `DEMO-ZONE` polygons are approximations for demonstration and testing, not survey boundaries. |
| Satellite telemetry | `data/firms_sample.csv` | Deterministic synthetic fixtures for offline runs and CI. Not live measurements. |
| Protocol corpus | `data/sops/` | One reference document, `ndma_industrial_fire_sop.md`, modelled on NDMA emergency guidance. Not an official publication. Check any protocol against its source before operational use. |

`data/README.md` records the same status for each file.

## Testing and quality

```bash
ruff check .
ruff format --check .
pytest --cov=app --cov=mcp_server --cov-report=term-missing
bandit -ll -r app mcp_server data
pip-audit -r requirements.txt
```

The suite has 74 tests and about 93% line coverage. CI runs two jobs: `lint-and-test`, which runs format and lint checks, Bandit, and the tests with a 90% coverage gate; and `docker-build`, which builds the image.

Dashboard tests check the served page's contract: the sign-in flow, the bearer token on each API call, the element IDs the script uses, layout order, escaping of server text, and the palette. They do not run the JavaScript in a browser.

## Known limitations

These are recorded so that they are visible.

- **The login rate limiter is per process.** Replicas or workers each keep their own counter, so the effective limit multiplies. Use one instance, or move the counter to shared storage before scaling out.
- **Behind a reverse proxy, set `FORWARDED_ALLOW_IPS`** to the proxy's address. Otherwise every user shares the proxy's IP, and one attacker can lock out all operators for a minute.
- **Live integrations are unverified in this repository.** Live Groq and live NASA FIRMS calls are covered by mocks and sample data only.
- **The dashboard has no browser test.** Its tests check the HTML and the script's contract, not its behaviour in a browser.
- **The stylesheet is served from a static file, but the Google Fonts and Leaflet hosts are external.** If those services are unavailable, the page falls back to system fonts and the map does not load.
- **Spatial distance is approximate.** The nearest-boundary search runs in raw degrees, and the final distance is geodesic. The 500 m safety buffer uses a local degree-to-metre scaling.
- **Clustering uses single-linkage DBSCAN.** Over the 21-day window it can chain distant detections into one cluster. This is a recorded design decision.
- **A facility with fewer than two historical values** gets a relative percentage deviation rather than a MAD z-score.
- **The batch endpoint processes hotspots one at a time** within one transaction. It is deliberate, to preserve deduplication order, but slower than parallel processing.
- **The copilot's abstention threshold has not been calibrated** against a validation set.
- **The protocol corpus contains one document.** Answers are only as complete as that document.
- **The protocol corpus is not an official NDMA publication.**
- **Metrics are in-process counters.** They reset on restart and are not shared across instances.
- **There is no distributed tracing and no alerting.**

## Repository layout

```
app/
  api/        HTTP routes: auth, verification, RAG, health, metrics, dashboard
  core/       Configuration, security, rate limiting, logging, exceptions
  db/         SQLAlchemy models and session management
  engine/     Spatial attribution, persistence, classification, pipeline
  rag/        Chunking, hybrid retrieval, copilot
  schemas/    Pydantic request and response models
  services/   NASA FIRMS client
  ui/         Dashboard template and static assets
data/         Facilities, FIRMS sample telemetry, protocol corpus, seed and retention scripts
mcp_server/   MCP tools over stdio
alembic/      Database migrations
tests/        Unit, API, engine, MCP, and dashboard contract tests
```

## Contributing and license

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

Licensed under the MIT License. See [LICENSE](LICENSE).