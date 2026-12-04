# Observability (PDF §11 "Observe", §13.7)

## Health

| Endpoint | Meaning |
|---|---|
| `GET /health` | Liveness: the process answers (`{"status":"ok","version":...}`) |
| `GET /ready` | Readiness: data loaded, queue computable, case DB reachable. Returns 503 if the queue cannot be computed. If the case DB is down it returns 200 with `case_db:false` and a note (degraded read-only). |

The Docker `HEALTHCHECK` and the compose `healthcheck` both poll `/ready`.

## Metrics (`GET /metrics`, Prometheus text format)

| Metric | Type | Labels | Covers |
|---|---|---|---|
| `nh_http_requests_total` | counter | method, route, status | API |
| `nh_http_request_duration_seconds` | histogram | route | API latency |
| `nh_ingest_rows_total` | counter | source, outcome (accepted, updated, rejected, duplicates_identical) | Ingest |
| `nh_role_runs_total` | counter | role, status (ok, error, disabled, unavailable) | Intelligence workers |
| `nh_role_latency_seconds` | histogram | role | Intelligence workers |
| `nh_queue_compute_seconds` | histogram | | Fusion and ranking recompute |
| `nh_fusion_decisions_total` | counter | mode, next_step, review_required | Fusion outcomes |
| `nh_case_transitions_total` | counter | action | Case workflow |
| `nh_queue_review_required` | gauge | | Items needing human review |
| `nh_degraded_dmas` | gauge | | DMAs in degraded mode |
| `nh_fallback_ranker_active` | gauge | | 1 when the fallback ranker is used |
| `nh_case_db_up` | gauge | | Case DB health |
| `nh_data_clock_timestamp_seconds` | gauge | | Latest event time in the data |

## Logs (JSON lines, stdout and `LOG_FILE`)

These events are logged. Report text and lat/lon are redacted, and request bodies are never logged.

- **Service:** `service_started`, `service_stopped`.
- **Requests:** `http_request` with method, route, status, duration_ms and request_id. `x-request-id` is echoed back.
- **Ingest:** run, file and row events (in `data/processed/<run>/ingest_log.jsonl`). Rejections are written to `rejections.jsonl` with reason codes.
- **Fusion:** `queue_recomputed` with mode, data clock, version, the top 3 items (DMA, priority, confidence, review flag), degraded DMAs and role health. `role_failed` and `fusion_failed` on errors.
- **Cases:** `case_created` and `case_transition` with case_id, action, actor and status; `scenario_applied`, including cases closed by a work order.
- **Resilience:** `role_toggled`, `fusion_toggled`, `case_db_toggled`, `case_db_unavailable`, `state_reset`.

Example (from `docker compose logs app`):

```json
{"ts": "2026-12-04T06:32:24.422913Z", "level": "INFO", "logger": "neurahack.api", "event": "queue_recomputed", "mode": "degraded", "as_of": "2025-12-01T18:00:00Z", "version": 5, "top": [["DMA-GUL-014", 40.8, 0.45, true], ["DMA-MDP-007", 34.3, 0.35, true], ...]}
{"ts": "2026-12-04T06:32:24.407484Z", "level": "WARNING", "logger": "neurahack.api", "event": "case_db_toggled", "available": false}
```

## Dashboard

`docker compose --profile monitoring up` starts:

- Prometheus at http://localhost:9090, scraping `app:8000/metrics` every 5 s;
- Grafana at http://localhost:3000, with anonymous viewer access and a provisioned dashboard "NeuraHack NRW Command - Service".

The dashboard shows:

- status tiles: Case DB up, fallback active, degraded DMAs, items needing review, data clock;
- request rate by route;
- latency p50, p95 and p99;
- HTTP errors;
- role runs by status;
- ingested rows;
- queue recompute and role latency p95;
- case transitions;
- fusion outcomes.

Evidence:

- `docs/evidence/grafana_dashboard.png` was captured while scenarios and resilience toggles were exercised. It shows the 401/503 error responses produced by the token check and the DB-outage demo.
- At that point, Prometheus target health was `up` and `nh_degraded_dmas` was 2 after scenario C.
