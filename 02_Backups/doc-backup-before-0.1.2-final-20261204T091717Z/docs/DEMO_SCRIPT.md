# Live demo script (PDF §9, §10, §14)

The PDF says to prepare **both B and C**: the judge picks one, and tied teams may be asked to replay B and C together. Each block below takes about 3 minutes. Every step uses the operator UI. The equivalent `curl` command is given for a fallback.

## Demo safety rules (read first)

The demo runs as the Docker Compose project **`nhdemo`**. `docker-compose.yml` says `name: neurahack`, which is the development stack, so **every** compose command for the demo passes `-p nhdemo`. Without it, compose attaches to a different project and a different case database.

Cases and their audit history are kept throughout the demo. Existing cases (for example CASE-0001) must still be there afterwards.

| Never do this during the demo | Why |
|---|---|
| Tick **"also clear cases"** next to **Reset to baseline** | Deletes every case and its audit history |
| `POST /api/scenarios/reset?reset_cases=true` | Same as above |
| `docker compose down -v`, `docker volume rm`, `docker volume prune`, `docker system prune` | Deletes the case database volume |
| Any compose command without `-p nhdemo` | Targets the wrong project and database |

**Reset to baseline** with the box **unticked** is safe. It resets only the in-memory scenario state (applied scenarios, work orders, metrics) and keeps every case and audit event. The response says `"cases_reset": false`.

## 0. Setup (before judges arrive)

Work in the deployed package folder (on the demo laptop: `~/nh-demo/neurahack-nrw-0.1.1`).

```bash
cd ~/nh-demo/neurahack-nrw-0.1.1
cp -n .env.example .env        # first launch only; then set NEURAHACK_ADMIN_TOKEN (and GRAFANA_ADMIN_PASSWORD)
docker compose -p nhdemo up -d --wait app          # add --build on the first launch only
docker compose -p nhdemo ps                        # nhdemo-app-1 ... (healthy)
curl -s localhost:8000/ready                       # {"ready":true,...}
curl -s localhost:8000/api/status | grep -o '"version":"[^"]*"'   # "version":"0.1.1"
```

**Monitoring (Grafana).** Ports 3000 and 9090 must be free. If the development project's monitoring is running, stop only those two containers first (no volumes are touched), then start the demo's monitoring:

```bash
docker compose -p neurahack stop prometheus grafana   # only if the dev monitoring holds ports 3000/9090
docker compose -p nhdemo --profile monitoring up -d
curl -s 'localhost:9090/api/v1/targets' | grep -o '"health":"[a-z]*"'   # "health":"up"
```

1. Open http://localhost:8000. Go to **System & resilience**, paste the admin token and click **Use**.
2. Open http://localhost:3000 for the Grafana dashboard "NeuraHack NRW Command - Service". It allows anonymous read-only viewing.
3. Return to the baseline **without clearing cases**: **Data & scenarios → Reset to baseline**, with "also clear cases" **unticked**.
4. Check that the existing cases are still listed on the **Cases** tab (for example CASE-0001).

Shell helpers for the fallback commands:

```bash
set -a; . ./.env; set +a; B=http://127.0.0.1:8000; H="X-Admin-Token: $NEURAHACK_ADMIN_TOKEN"
curl -s -X POST -H "$H" "$B/api/scenarios/reset"           # cases kept: {"status":"reset to baseline","cases_reset":false}
curl -s $B/api/cases | python3 -c "import json,sys; [print(c['case_id'], c['dma_id'], c['status'], c['owner']) for c in json.load(sys.stdin)]"
```

**Optional pre-demo safety copy of the case database.** This uses SQLite's online backup. It opens the live database read-only and writes a copy to a new folder on the host:

```bash
BK=~/nhdemo-case-db-$(date -u +%Y%m%dT%H%M%SZ); mkdir "$BK"
docker exec nhdemo-app-1 python -c "import sqlite3; s=sqlite3.connect('file:/var/lib/neurahack/cases.sqlite3?mode=ro', uri=True); d=sqlite3.connect('/tmp/cases-backup.sqlite3'); s.backup(d); d.close()"
docker cp nhdemo-app-1:/tmp/cases-backup.sqlite3 "$BK"/cases.sqlite3
```

**Cases that already exist.** Case IDs continue from the existing ones, so a new case may be CASE-0002 or higher. A DMA can have only one active case. If the UI shows "Active case …" instead of **Open case**, or the API returns 409 "already has active case", use that existing case. Do not clear cases to make room.

## 1. Baseline tour (1 min): the queue, factors, four roles and fusion

- **Ranked queue.** #1 DMA-MDP-007 (68.9) and #2 DMA-GUL-014 (67.6), both "Suspected loss – needs verification" with next step acoustic verification. MDP-007 is flagged **review required** because rule P5 fired: night-flow uplift and a demand increase together, so this is multi-cause.
- **Click GUL-014.** Point out:
  - the explanation, in the same format as the PDF example: +18.3% vs the 28-day baseline, WO-8831 open about 13 days (13.3 at the baseline data clock), clinic about 147 m away;
  - the Bangla alert;
  - the "Ranking factors" table, where all four roles contribute;
  - "Evidence by intelligence role";
  - "Alternatives considered".
- **Crew limit.** Only CREW-N1 is available and it has 2 slots, so it is suggested for the top two items. The UI says "suggestion only"; nothing is dispatched.

## 2. Scenario B: report flood with stable metrics (rehearsed)

1. **Data & scenarios → Apply B**, or `curl -s -X POST -H "$H" $B/api/scenarios/B/apply`.
2. The JSON shows `rejected: 0` and `affected_dmas: [DMA-DHN-003]` (row counts are on the Data tab under "Ingest runs"). In the citizen-reports table, the three reports without a hint are mapped by the gazetteer (`mapping_method=gazetteer`), and RPT-1010 shows a language mismatch (Banglish labelled en).
3. **Queue → DMA-DHN-003** rises to #3 with priority 13.1. It does **not** outrank the DMAs that have physical evidence. Show:
   - **10 reports in 6 h, 6 unique incidents** (dedup and clustering);
   - status "Unusual pattern – needs verification", next step **verification first: call back reporters or do a site check**;
   - "Where signals disagree": **P4 reports_vs_scada**, since night flow is −0.1% vs baseline with no pressure event. Hydraulic confidence is halved and confidence capped at **0.50 (medium)**, review required;
   - caveat "80% of reports are social-media posts; repeated posts are not independent confirmation".
4. **Case flow.** Click **Open case for DMA-DHN-003**, then on the Cases tab:
   - `assign` is refused without a review note, because the case was flagged review_required. Enter a note and assign it with owner `coordinator:op-1`.
   - Then `acknowledge`, then `resolve` with code `duplicate_reports_no_fault` or `no_leak_found`, then `close`.
   - Show the audit trail and **Export audit CSV**.

## 3. Scenario C: stale or delayed pressure ingest (rehearsed)

1. **Apply C**, or `curl -s -X POST -H "$H" $B/api/scenarios/C/apply`.
2. The banner reads: **DEGRADED MODE for DMA-GUL-014, DMA-MDP-007**. The ingest chip shows "degraded".
3. **GUL-014** (feed stale):
   - confidence 0.45 (medium), review required;
   - "Pressure feed stale: last live 2025-12-01T14:32:00Z, 208 min before the data clock (rank basis frozen at last live data)";
   - metric values labelled "last known readings from 2025-12-01T00:00:00Z … not current measurements";
   - next step "Confirm readings manually (feed not live), then acoustic crew".
4. **MDP-007** (feed offline): confidence **0.35 (low)**, review required. **DHN-003** (feed live) stays in normal mode.
5. Grafana shows `Degraded DMAs = 2` and the Items-needing-review count rising.
6. **End-to-end flow** (detect → explain → prioritize → assign → monitor → recover): continue with **section 4, Scenario E**, on GUL-014.

## 4. Scenario E: work order closed, case closed in audit, rank refresh

This is the safe sequence. It creates **one new case** and never clears existing ones. The new case and its audit history stay in the database afterwards.

**Before you start (check all three):**

1. **WO-8831 is still open.** Scenario E must not have been applied since the last reset or restart:
   ```bash
   curl -s $B/api/scenarios | python3 -c "import json,sys; print('applied:', [s['scenario'] for s in json.load(sys.stdin)['applied']])"
   ```
   If `E` is listed, click **Reset to baseline** with "also clear cases" **unticked** (or `curl -s -X POST -H "$H" "$B/api/scenarios/reset"`).
2. **DMA-GUL-014 has no active case.** If it already has one, use that case (it is linked to WO-8831 and will also close).
3. **CREW-N1 has a free slot.** It allows 2 active jobs. CREW-N2 is busy and is refused.

**Steps** (UI first, `curl` fallback):

1. **Create the case.** **Queue → DMA-GUL-014 → Open case for DMA-GUL-014**. The new case is linked to **WO-8831**.
   ```bash
   CID=$(curl -s -X POST $B/api/cases -H 'Content-Type: application/json' \
     -d '{"dma_id":"DMA-GUL-014","actor":"coordinator:op-1"}' \
     | python3 -c "import json,sys; c=json.load(sys.stdin); print(c['case_id']); print('linked:', c['linked_wo_ids'], file=sys.stderr)")
   echo "$CID"                                     # e.g. CASE-0002; linked: ['WO-8831']
   ```
2. **Assign an owner and a crew.** On the **Cases** tab: `assign`, owner `coordinator:op-1`, crew `CREW-N1`, plus a review note. The note is required if the case was flagged review_required. Show ownership (PDF §4): sent to **CREW-N1**, owner **coordinator:op-1**, the next step, and status **assigned**.
   ```bash
   curl -s -X POST $B/api/cases/$CID/actions -H 'Content-Type: application/json' \
     -d '{"action":"assign","actor":"coordinator:op-1","owner":"coordinator:op-1","crew_id":"CREW-N1","review_note":"Evidence reviewed; acoustic verification before any excavation."}' \
     | python3 -c "import json,sys; c=json.load(sys.stdin); print(c['status'], c['owner'], c['sent_to_crew'], c['assignee_role'])"
   # assigned coordinator:op-1 CREW-N1 crew_lead_night
   ```
3. **Apply Scenario E.** Click **Data & scenarios → Apply E**. The response lists the case under `cases_closed_by_work_order`.
   ```bash
   curl -s -X POST -H "$H" $B/api/scenarios/E/apply \
     | python3 -c "import json,sys; print(json.load(sys.stdin)['cases_closed_by_work_order'])"
   # [{'case_id': '<CID>', 'wo_id': 'WO-8831'}]
   ```
4. **Verify the closure and the audit history.** Open the case on the **Cases** tab and expect:
   - status **closed**, resolution **leak_repaired**, owner unchanged;
   - history **create → assign → work_order_closed**. The last event is by `system:work-order-sync` and records `wo_id` WO-8831, `closed_at` 2025-12-01T20:15:00Z, the resolution, and the preserved owner and assignee role.

   Then click **Export audit CSV**. Fallback:
   ```bash
   curl -s $B/api/cases/$CID | python3 -c "import json,sys; c=json.load(sys.stdin); print(c['status'], c['resolution_code'], c['owner']); [print(' ', e['action'], e['from_status'], '->', e['to_status'], e['actor']) for e in c['events']]"
   curl -s $B/api/audit/export.csv | grep "$CID"
   ```
5. **Rank refresh (recover).** On the **Queue**, GUL-014's priority drops because night flow has normalised.
6. **Earlier cases are untouched.** The **Cases** tab still lists every earlier case (for example CASE-0001) with its status and history.

**Replaying E again.** A closure is applied to a case only once. To show E again, click **Reset to baseline** with the box **unticked** (WO-8831 reopens in memory). Then create a **new** GUL-014 case (the previous one is closed and stays in the audit), assign it, and apply E.

## 5. B and C together (tie-break)

**Reset to baseline** with "also clear cases" **unticked**, then Apply B, then Apply C. DHN-003 stays verification-first and GUL-014 and MDP-007 are degraded. Expected top 3:

| DMA | Priority | Confidence |
|---|---:|---:|
| GUL-014 | 40.8 | 0.45 |
| MDP-007 | 34.3 | 0.35 |
| DHN-003 | 13.1 | 0.50 |

All three are review required. (These values were measured on the baseline with no active crew assignments.)

## 6. Resilience (PDF §10): pick any

Use the **System & resilience** tab, or the `curl` commands below.

| Condition | Action | What you see |
|---|---|---|
| One role down | "Disable reports role" | Chip `reports: disabled`. Each item lists gap "reports", rule P1, review required. The queue keeps working. |
| Model service unavailable | "Simulate model/fusion service down" | Red banner "FALLBACK RANKER ACTIVE". Policy `fallback-ranker-1.0`. Every item has confidence `null` and review required. No auto-dispatch. |
| DB issue | "Simulate case DB outage" | `/api/cases` returns 503 "read-only". Queue and evidence are still served. `/ready` reports case_db false. Grafana Case DB up = 0. |
| Invalid ingest | Data tab, "Run official invalid_ingest.csv test" | 6 of 6 rejected with reason codes; the store is unchanged; logged |
| Service restart | `docker compose -p nhdemo restart app` | Healthy again in about 6 s. Cases and audit history persist. Scenarios reset to the reproducible baseline. |

```bash
curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"enabled":false}' $B/api/admin/roles/reports
curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"available":false}' $B/api/admin/fusion
curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"available":false}' $B/api/admin/case-db
curl -s -X POST $B/api/ingest-test/invalid
docker compose -p nhdemo logs app | grep -E 'role_toggled|fusion_toggled|case_transition|scenario_applied'
```

Remember to restore each toggle afterwards (`true`). The case-DB outage toggle only simulates an outage. It does not delete or change cases.

## 7. Load test (if asked)

```bash
.venv/bin/python scripts/loadtest.py --levels 10 25 50 --duration 10
```

Results and method are in `docs/LOAD_TEST_REPORT.md`.
