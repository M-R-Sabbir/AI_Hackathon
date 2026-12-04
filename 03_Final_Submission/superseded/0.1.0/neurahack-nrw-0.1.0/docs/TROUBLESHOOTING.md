# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Cannot connect to the Docker daemon` | Docker Desktop is not running | Start Docker Desktop, then wait for `docker info` to succeed |
| `port is already allocated` (8000, 9090 or 3000) | Another process uses the port | Set `APP_PORT=8001` in `.env`, or stop the other process (`lsof -i :8000`) |
| Admin buttons answer "admin actions disabled" (503) | `NEURAHACK_ADMIN_TOKEN` is not set | Set it in `.env` and run `docker compose up -d` (recreates the container) |
| Admin buttons answer 401 | The token in the UI does not match `.env` | System tab: paste the token and click **Use**. It is kept only for the browser session. |
| App container `unhealthy` | `/ready` failed: data could not be loaded | `docker compose logs app`. Check that `data/Data_Pack/` exists in the build context. |
| Queue looks "stuck" on old scenario state | Scenario state is in memory by design | **Reset to baseline** (Data tab) or `POST /api/scenarios/reset` |
| Cases from an earlier demo are still there | Cases persist in the `case-db` volume | Reset with "also clear cases", or `docker compose down -v` (**deletes all cases**) |
| Grafana panels say "No data" | Monitoring profile not started, or no traffic yet | `docker compose --profile monitoring up -d`, then use the UI for a minute |
| `assign` refused with "review note is required" | The case was opened while `review_required` was set | Intended (human review boundary). Enter a review note. |
| `assign` refused with "capacity" or "busy" | The crew is at `max_jobs_per_shift`, or not available | Intended (crew limits). Pick another crew or resolve an existing case. |
| Local run: `ModuleNotFoundError: neurahack` | Package not installed in the venv | `python -m venv .venv && .venv/bin/pip install -c requirements.lock -e ".[dev]"` |
| Python load test throughput lower than ApacheBench | The Python generator is CPU-bound on the same host | Expected; see `docs/LOAD_TEST_REPORT.md` §4 |
