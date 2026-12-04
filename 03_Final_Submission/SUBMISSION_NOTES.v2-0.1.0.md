# NeuraHack 2026: final submission package

| Item | Value |
|---|---|
| Project | NRW Command: Water Loss & Leak Prioritization Command Platform |
| Version | 0.1.0 |
| Source commit | `698519b` (repository `01_project`, branch `main`) |
| Prepared | 2026-12-04 |
| Independently verified | 2026-12-04, see `VERIFICATION_REPORT.md` |

## Contents

| Path | What it is |
|---|---|
| `neurahack-nrw-0.1.0.zip` | **The submission.** 110 files (140 entries including directories), identical to commit `698519b`. No `.env`, venv or database. |
| `neurahack-nrw-0.1.0/` | The same content, already extracted. Verified identical to the ZIP with `diff -r`. |
| `SHA256SUMS` | Checksum of the ZIP. Check it with `shasum -a 256 -c SHA256SUMS`. |
| `VERIFICATION_REPORT.md` | Results of the final independent verification |
| `verification/` | The end-to-end check script and a UI screenshot from the submission build |
| `SUBMISSION_NOTES.v1-original.md` | The first version of this file, kept unchanged |

Start with `README.md` inside the package. The required deliverables (PDF §13) are listed in `REQUIREMENTS_TRACEABILITY.md`, section "Deliverables".

## Launch (tested)

You need Docker with Compose v2 and free port 8000 (plus 3000 and 9090 for monitoring).

```bash
unzip neurahack-nrw-0.1.0.zip && cd neurahack-nrw-0.1.0
cp .env.example .env
# put a token in .env: NEURAHACK_ADMIN_TOKEN=<value from: python3 -c "import secrets; print(secrets.token_urlsafe(24))">
# and, if you use monitoring, GRAFANA_ADMIN_PASSWORD=<your password>
docker compose up -d --build                        # app only
# or: docker compose --profile monitoring up -d --build   (adds Prometheus :9090 and Grafana :3000)
curl -s http://127.0.0.1:8000/ready                 # expect {"ready":true,...}
```

Then open http://127.0.0.1:8000. In the **System & resilience** tab, paste the token and click **Use**.

If no `.env` exists, the app still starts, but the admin and demo controls (scenario replay, resilience toggles, uploads) are disabled and return 503.

## Demo (tested commands; full script in `docs/DEMO_SCRIPT.md`)

```bash
set -a; . ./.env; set +a; B=http://127.0.0.1:8000; H="X-Admin-Token: $NEURAHACK_ADMIN_TOKEN"
curl -s -X POST -H "$H" "$B/api/scenarios/reset"          # in-memory reset; cases are KEPT
curl -s -X POST -H "$H" "$B/api/scenarios/B/apply"        # Scenario B: report flood -> verification-first
curl -s -X POST -H "$H" "$B/api/scenarios/C/apply"        # Scenario C: stale/offline feeds -> degraded mode
curl -s -X POST "$B/api/ingest-test/invalid"              # official invalid_ingest.csv: 6/6 rejected
```

Everything above can also be done in the UI under **Data & scenarios**.

## Case-data safety (read before the demo)

Cases are stored in the Docker named volume **`neurahack_case-db`**. They survive `restart`, container recreation, `up --build`, and `down`/`up` (all tested). Three actions **delete all cases**:

1. **`docker compose down -v`**. The `-v` flag removes the named volumes declared in `docker-compose.yml`, including `case-db`. This is standard Docker behaviour (tested on an isolated copy). Use `docker compose down` without `-v`.
2. **Reset with "also clear cases"**, or `POST /api/scenarios/reset?reset_cases=true`. This deletes every case and case event, and needs the admin token. Without that option, reset keeps cases.
3. **`docker volume rm neurahack_case-db`**, or `docker volume prune`.

`docker-compose.yml` fixes the project name to `neurahack`. On a machine that already runs this project (for example the development Mac), a plain `docker compose` command run from **any** copy, including this extracted folder, controls the **same** containers and volume. To run a separate copy safely, give it its own project name: `docker compose -p <other-name> …`.

To back up cases before risky operations:

```bash
docker compose exec -T app python -c "import sqlite3; s=sqlite3.connect('file:/var/lib/neurahack/cases.sqlite3?mode=ro', uri=True); d=sqlite3.connect('/tmp/cases-backup.sqlite3'); s.backup(d); d.close()"
docker cp neurahack-app-1:/tmp/cases-backup.sqlite3 ./cases-backup.sqlite3
```

## Errata for documents inside the ZIP

These are corrections only. The ZIP is left unchanged so that its checksum stays valid.

| Document | Says | Correct statement |
|---|---|---|
| `README.md` and `docs/DEMO_SCRIPT.md` | `cd 01_project` | That is the development folder name. In this package use `cd neurahack-nrw-0.1.0`. |
| `ARCHITECTURE.md`, `docs/RESPONSIBLE_DESIGN.md` | Case audit is "append-only" | Append-only during normal operation: no endpoint edits or deletes an event. The admin reset with `reset_cases=true` deletes all cases and events (see above). |
| `docs/DEMO_SCRIPT.md` §0 | Reset "with 'also clear cases' ticked" before judges arrive | Only do this if you intend to delete all existing cases. Otherwise reset without that option. |
| `docker-compose.yml` | `GF_SECURITY_ADMIN_PASSWORD: ${GRAFANA_ADMIN_PASSWORD:-change-me-local-only}` | If `GRAFANA_ADMIN_PASSWORD` is not set, Grafana's admin password is this known default. Grafana is bound to 127.0.0.1 only, but set the variable in `.env`. |
| `README.md` | `.venv/bin/python -m neurahack.ingest all` is quiet | It prints rejection log lines for the invalid-ingest test even with `--quiet`. This is cosmetic; the exit code is 0. |

## Pending official confirmation (not assumed)

- **Submission format**: unknown. A ZIP and an extracted folder are provided.
- **Submission deadline**: unknown.
- **Load-test levels**: 10/25/50 concurrent users are provisional. The PDF says only "modest concurrency".

## Changes to this file

| Version | Date | Change |
|---|---|---|
| v1 | 2026-12-04 | Original (kept as `SUBMISSION_NOTES.v1-original.md`). It said "140 files"; the correct figure is 110 files, or 140 ZIP entries including directories. |
| v2 | 2026-12-04 | After verification: corrected the file count; added tested launch and demo commands, case-data safety warnings (`-v`, fixed project name, reset option), a backup command, errata, and a link to the verification report. No file inside the ZIP was changed. |
