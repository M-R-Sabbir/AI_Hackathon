# Live demo script (PDF §9, §10, §14)

The PDF says to prepare **both B and C**: the judge picks one, and tied teams may be asked to replay B and C together. Each block below takes about 3 minutes. Every step uses the operator UI. The equivalent `curl` command is given for a fallback.

## 0. Setup (before judges arrive)

```bash
cd 01_project
cp -n .env.example .env        # then set NEURAHACK_ADMIN_TOKEN (and GRAFANA_ADMIN_PASSWORD)
docker compose --profile monitoring up -d --build
curl -s localhost:8000/ready   # {"ready":true,...}
```

1. Open http://localhost:8000. Go to **System & resilience**, paste the admin token and click **Use**.
2. Open http://localhost:3000 for the Grafana dashboard "NeuraHack NRW Command - Service". It allows anonymous read-only viewing.
3. Reset to a clean state: **Data & scenarios → Reset to baseline** with "also clear cases" ticked.

Shell helpers for the fallback commands:

```bash
set -a; . ./.env; set +a; B=http://127.0.0.1:8000; H="X-Admin-Token: $NEURAHACK_ADMIN_TOKEN"
curl -s -X POST -H "$H" "$B/api/scenarios/reset?reset_cases=true"
```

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
6. **End-to-end flow** (detect → explain → prioritize → assign → monitor → recover):
   - open a case on GUL-014;
   - assign it to CREW-N1 with a review note;
   - **Apply E**: WO-8831 is closed and the case moves to `closed` automatically. The audit event `work_order_closed` preserves the owner and records the resolution `leak_repaired`.
   - The GUL-014 rank drops (night flow normalised). This is the "recover" step.

## 4. B and C together (tie-break)

Reset, then Apply B, then Apply C. DHN-003 stays verification-first and GUL-014 and MDP-007 are degraded. Expected top 3:

| DMA | Priority | Confidence |
|---|---:|---:|
| GUL-014 | 40.8 | 0.45 |
| MDP-007 | 34.3 | 0.35 |
| DHN-003 | 13.1 | 0.50 |

All three are review required.

## 5. Resilience (PDF §10): pick any

Use the **System & resilience** tab, or the `curl` commands below.

| Condition | Action | What you see |
|---|---|---|
| One role down | "Disable reports role" | Chip `reports: disabled`. Each item lists gap "reports", rule P1, review required. The queue keeps working. |
| Model service unavailable | "Simulate model/fusion service down" | Red banner "FALLBACK RANKER ACTIVE". Policy `fallback-ranker-1.0`. Every item has confidence `null` and review required. No auto-dispatch. |
| DB issue | "Simulate case DB outage" | `/api/cases` returns 503 "read-only". Queue and evidence are still served. `/ready` reports case_db false. Grafana Case DB up = 0. |
| Invalid ingest | Data tab, "Run official invalid_ingest.csv test" | 6 of 6 rejected with reason codes; the store is unchanged; logged |
| Service restart | `docker compose restart app` | Healthy again in about 6 s. Cases persist. Scenarios reset to the reproducible baseline. |

```bash
curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"enabled":false}' $B/api/admin/roles/reports
curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"available":false}' $B/api/admin/fusion
curl -s -X POST -H "$H" -H 'Content-Type: application/json' -d '{"available":false}' $B/api/admin/case-db
curl -s -X POST $B/api/ingest-test/invalid
docker compose logs app | grep -E 'role_toggled|fusion_toggled|case_transition|scenario_applied'
```

Remember to restore each toggle afterwards (`true`).

## 6. Load test (if asked)

```bash
.venv/bin/python scripts/loadtest.py --levels 10 25 50 --duration 10
```

Results and method are in `docs/LOAD_TEST_REPORT.md`.
