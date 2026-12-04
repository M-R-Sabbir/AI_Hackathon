# NRW Command: Water Loss & Leak Prioritization Command Platform

This is the NSUCEC NeuraHack 2026 Final entry. It is a decision-support platform for a water utility control room.

What it does:

- ingests DMA metrics, pressure events, work orders and citizen reports, with schema validation;
- runs **four intelligence roles** (temporal/NRW anomaly, hydraulic stress, citizen-report NLP, impact);
- **fuses** the roles with an explicit conflict policy into a ranked investigation queue with confidence and `review_required`;
- supports human-owned **cases** with an append-only audit trail;
- stays honest about uncertainty when feeds are stale or a model is down.

It runs on CPU only. All data is synthetic, and it never dispatches, bills or controls anything automatically.

**Screenshots:** `docs/evidence/ui_scenarioC_GUL014.png` (degraded mode), `docs/evidence/ui_scenarioB_DHN003.png` (report flood), `docs/evidence/ui_case_audit.png`, `docs/evidence/grafana_dashboard.png`.

## Quick start (Docker, recommended)

**Prerequisites**

- Docker Engine or Docker Desktop with Compose v2. Tested with Docker 29.7.2 and Compose v5.5.1.
- Internet access the first time, to pull `python:3.14-slim` (plus `prom/prometheus` and `grafana/grafana` if monitoring is used).
- Free ports 8000 (and 9090/3000 for monitoring).

```bash
cd 01_project
cp .env.example .env
# Edit .env: set NEURAHACK_ADMIN_TOKEN (enables scenario replay and resilience controls). Generate one with:
#   python3 -c "import secrets; print(secrets.token_urlsafe(24))"
docker compose up --build                       # app only
# or, with Prometheus + Grafana:
docker compose --profile monitoring up --build
```

**Confirm health**

```bash
curl -s http://127.0.0.1:8000/health    # {"status":"ok",...}
curl -s http://127.0.0.1:8000/ready     # {"ready":true,"checks":{...}}
```

**Open**

| URL | What it is |
|---|---|
| http://127.0.0.1:8000 | Operator UI |
| http://127.0.0.1:8000/docs | API docs |
| http://127.0.0.1:8000/metrics | Prometheus metrics |
| http://127.0.0.1:3000 | Grafana, anonymous viewer (monitoring profile) |
| http://127.0.0.1:9090 | Prometheus (monitoring profile) |

**How the Data_Pack is loaded.** The image contains `data/Data_Pack/`, an unchanged extraction of the official `Data_Pack.zip`. At startup the service loads the 8 baseline sample files and `dma_boundaries.geojson`, then the labelled generated history, all through schema validation. Scenarios A–E are replayed from the same folder through the UI (**Data & scenarios** tab) or the API:

```bash
set -a; . ./.env; set +a
curl -s -X POST -H "X-Admin-Token: $NEURAHACK_ADMIN_TOKEN" http://127.0.0.1:8000/api/scenarios/B/apply
curl -s -X POST -H "X-Admin-Token: $NEURAHACK_ADMIN_TOKEN" "http://127.0.0.1:8000/api/scenarios/reset?reset_cases=true"
```

**Stop:** `docker compose down`. Add `-v` to also delete the case database volume.

## Local development (no Docker)

Requires Python ≥ 3.11. Only 3.14.7 has been tested.

```bash
cd 01_project
python3 -m venv .venv
.venv/bin/pip install -c requirements.lock -e ".[dev]"
.venv/bin/python -m pytest -q                              # 49 tests
.venv/bin/python -m neurahack.ingest all                   # ingest CLI: baseline, invalid test, scenarios, holdout
.venv/bin/python scripts/validate.py                       # offline validation vs ground_truth_tag
NEURAHACK_ADMIN_TOKEN=<your-token> .venv/bin/uvicorn neurahack.api.main:app --port 8000
```

**Ingest CLI** (`neurahack-ingest` or `python -m neurahack.ingest`):

| Command | What it does |
|---|---|
| `baseline` | Load the baseline files |
| `invalid-test` | Official rejection test |
| `scenario B C` | Replay scenarios |
| `holdout` | Holdout test |
| `generate-history` | Regenerate the history CSV |
| `all` | All of the above |

Outputs go to `data/processed/<run>/`: `quality_report.md`, `rejections.jsonl` and so on. Exit codes are 0 (ok), 1 (rejections, or the test failed) and 2 (file errors).

## Repository map

| Path | Content |
|---|---|
| `backend/neurahack/ingest/` | Schema-driven ingestion, scenario replay, quality reports |
| `backend/neurahack/datagen/` | Labelled generated history |
| `backend/neurahack/intel/` | Roles (`temporal`, `hydraulic`, `reports`, `impact`), `fusion`, `engine`, `explain` |
| `backend/neurahack/api/` | FastAPI app, case store, metrics and logging |
| `backend/neurahack/static/` | Operator UI |
| `tests/` | pytest: ingest, intelligence, API |
| `scripts/` | `loadtest.py`, `validate.py` |
| `deploy/` | Prometheus config, Grafana provisioning and dashboard |
| `data/Data_Pack/` | Official data (unchanged copy) |
| `data/generated/` | Generated history (copy) |
| `docs/` | Data note, responsible design, load test, observability, demo script, troubleshooting, evidence |

## Documentation

| Document | Purpose |
|---|---|
| `ARCHITECTURE.md` | Diagram (ingest → roles → fusion → app → monitoring), components, ranking maths |
| `REQUIREMENTS_TRACEABILITY.md` | Every PDF requirement mapped to code and verification |
| `DATA_CATALOG.md`, `docs/DATA_NOTE.md` | Data inventory; generation method, assumptions, limitations |
| `docs/RESPONSIBLE_DESIGN.md` | Human review boundaries, wording, false positives |
| `DECISIONS_AND_ASSUMPTIONS.md` | Engineering decisions, provisional assumptions, pending confirmations |
| `TEST_PLAN.md` | Tests and recorded results |
| `docs/LOAD_TEST_REPORT.md` | Load-test method and measured results |
| `docs/OBSERVABILITY.md` | Health, metrics, logs, dashboard |
| `docs/DEMO_SCRIPT.md` | Live demo for scenarios B and C, end-to-end flows, resilience |
| `docs/TROUBLESHOOTING.md` | Common problems |
| `PROJECT_STATUS.md`, `CHANGELOG.md` | Progress and history |

## Known limitations

- Temporal baselines use **generated** history, labelled as such (see `docs/DATA_NOTE.md`). Thresholds are not validated on real data.
- One worker. Scenario state lives in memory and resets on restart; cases persist.
- There is no user authentication. Admin actions use a shared token from `.env`, which is enough for a prototype.
- Map polygons exist for 2 of 8 DMAs.
- Verified from a clean git clone with a no-cache build on the development host; not yet tried on a second machine.
