# Final independent verification: 2026-12-04

**Method.** Every check below was actually executed.

- Workflow, scenario and restart tests ran on an **isolated** Docker stack: project `nhverify`, port 8020, its own volume. It was built from a copy of the extracted submission.
- The existing stack (project `neurahack`, port 8000) and its case database were only **read**. They were never reset, recreated or deleted.
- Before any testing, a read-only snapshot of the existing case DB was saved to `02_Backups/case-db-snapshot-20261204T065118Z.sqlite3`. At that time the DB held 0 cases, 0 events and 0 synced closures, and passed `integrity_check`. It was already empty because the previous run had reset it with "also clear cases" during demo verification.

## Results

| # | Check | Result |
|---|---|---|
| 1 | ZIP contents | `shasum -c` OK; `unzip -t` OK. 110 files. All required documents, configs, scripts, UI, data and evidence are present. `data/Data_Pack` is byte-identical to the official `Data_Pack.zip` (`diff -r`). |
| 2 | Extracted folder vs ZIP vs git | `diff -r` identical across all three (git HEAD `698519b`). No `.env`, venv or DB in the package. |
| 3 | Test suite (fresh venv, submission copy) | **46 passed, 0 failed** (run twice). 1 warning: Starlette `TestClient` deprecation. `pip check` clean. |
| 3b | Ingest CLI `ingest all` | Exit 0. Baseline 337/337 accepted. invalid_ingest 6/6 rejected. A–E and B+C ok. Holdout ok. Store digests identical to the development run (reproducible). |
| 3c | `scripts/validate.py` | 18 PASS, 0 FAIL (10 label checks, 7 scenario checks, 1 leakage check) |
| 4 | Mandatory requirements | All mandatory rows of PDF §6, §7, §9 (B and C), §10, §11, §12 and §13 are evidenced by tests run in this verification (table below) |
| 5 | Startup and workflows, HTTP end-to-end (`verification/e2e_verify.py`) | **58 passed, 0 failed** on the second run. The first run had 57/1: the script expected 13 audit events, but the sequence it ran produces 12. The app's 12-event trail was correct and complete; the expectation was fixed. |
| 5b | UI | Rendered from the submission Docker build (`verification/ui_submission_build.png`) |
| 5c | Local, non-Docker launch | README `uvicorn` command: `/ready` true, UI 200 |
| 6 | Case persistence | 2 cases and 5 events with an identical digest after `restart`, `up --force-recreate` and `down` + `up`. After `down -v` the volume was removed and 0 cases remained (reproduced on the isolated volume only). |
| 7 | Scenarios A, B, C, D, E and B+C over HTTP | All pass (in item 5) |
| 8 | Docker | `compose config` valid with and without `.env`. Image runs as uid 10001. No `.env` in the image. Static path resolves. `pip check` clean inside the image. Healthy about 6 s after start. Monitoring on the existing stack: Prometheus target `up`, Grafana ok, dashboard present. |
| 9 | Hygiene | No real secrets, personal email or absolute home paths in tracked files. One **default credential**: `GRAFANA_ADMIN_PASSWORD` falls back to `change-me-local-only`. Doc paths resolve except `data/processed/`, which is created at runtime as documented. Every test name cited in the traceability matrix exists. |
| 9b | Load-test script (smoke) | 0 errors; 10 users p95 25.9 ms, 25 users p95 76.0 ms (8 s runs, isolated Docker stack) |
| 9c | Backups | Bundle passes `git bundle verify`. Its checksum is OK when checked from the workspace root: `02_Backups/SHA256SUMS` stores paths relative to `Neurahack/`. |
| 10 | SUBMISSION_NOTES accuracy | v1 had a wrong file count and no launch commands. Corrected in v2 (see its change table). |

## Mandatory requirements evidence (this verification)

| Requirement (PDF) | Evidence | Status |
|---|---|---|
| ≥2 ingest source types (§6) | ingest all: 8 tables, GeoJSON, scenario JSON | Satisfied |
| ≥2 risk pattern types with evidence (§6) | e2e: A billing artifact, B report cluster, D multi-cause; baseline night-flow uplift | Satisfied |
| Ranked queue with explicit factors (§6) | e2e "factors visible" | Satisfied |
| Lower confidence or fallback on missing, late or conflicting data (§6) | e2e C (0.45 / 0.35), fusion-down fallback | Satisfied |
| Case workflow assign → act → resolve/escalate, visible status (§6) | e2e: 12-event lifecycle plus CSV export | Satisfied |
| Operator UI (§6) | Screenshot from the submission build | Satisfied |
| Meaningful AI/ML (§6) | 4 roles contribute (e2e); validate.py | Satisfied |
| ≥3 roles, fusion, confidence or review_required (§7) | e2e "all 4 roles contribute"; P4 and P5 conflicts | Satisfied |
| Scenarios B and C replay correctly; B+C together (§9) | e2e | Satisfied |
| Resilience demo (§10) | e2e: role down, fusion down, DB down, invalid ingest | Satisfied |
| Reproducible deploy, health, logs or metrics, load test (§11) | Isolated compose build; `/ready`; `/metrics`; load smoke | Satisfied |
| No hard-coded secrets, input validation, PII redaction (§11) | Secret scan; 422/409 checks; ingest redaction tests | Satisfied, with the Grafana default noted |
| Invalid ingest rejected and logged (§12) | 6/6 with reason codes in the log | Satisfied |
| Extended history labelled; data note (§12) | 280 generated rows; `docs/DATA_NOTE.md` | Satisfied |
| Deliverables 1–10 (§13) | Present in the package | Satisfied. A live demo by the team still needs rehearsal. |

**Unsatisfied mandatory requirements: none found.**

**Not verifiable by us:**
- submission format and deadline;
- official load thresholds;
- a second, physically separate machine.

## Data-loss investigation: "adding -v also deletes the case database"

- **Cause.** Cases live in SQLite at `/var/lib/neurahack/cases.sqlite3` (`NEURAHACK_DB_PATH`). That path is mounted from the compose named volume `case-db`, which becomes `neurahack_case-db`. `docker compose down -v` removes the named volumes declared in the compose file, so the DB is deleted. This is standard Docker behaviour, not an application bug. It was reproduced on the isolated volume.
- **Real risk?** Yes, but only through an explicit command.

Related paths, all confirmed:

1. **Shared project name.** `name: neurahack` is fixed in `docker-compose.yml`. Any copy of the project on the same machine targets the same volume, so `down -v` run from the extracted submission folder would delete the development stack's cases.
2. **Admin reset.** `POST /api/scenarios/reset?reset_cases=true`, or the UI checkbox "also clear cases", runs `DELETE` on all case tables. It is token-gated and deliberate, but it contradicts the "append-only" wording in the docs (errata added).
3. **Manual removal.** `docker volume rm` or `docker volume prune`.

**Safe operations (tested):** `restart`, `up --force-recreate`, `up --build`, and `down` without `-v`.

**Mitigation applied.** Documentation only (`SUBMISSION_NOTES.md` v2): the warnings, the `-p <name>` advice, and a tested backup command. No code or compose change was made, because changing the project name would orphan the existing volume.

## Changes made during verification

| Change | Location | Safe because |
|---|---|---|
| Read-only snapshot of the existing case DB | `02_Backups/case-db-snapshot-20261204T065118Z.sqlite3` | New file. The source was opened `mode=ro`. |
| Kept the original notes | `03_Final_Submission/SUBMISSION_NOTES.v1-original.md` | Byte copy (sha256 `3a5e1942…1760`) |
| Rewrote the notes (v2) | `03_Final_Submission/SUBMISSION_NOTES.md` | Outside the ZIP. Lists its own changes. |
| Added this report and `verification/` | `03_Final_Submission/` | New files |
| ZIP, extracted folder, git repository, existing stack, originals | | **Unchanged** (checksums re-verified) |

The temporary verification stack `nhverify` and its volumes were removed after testing. They held only test data created during this verification.

---

# Addendum: version 0.1.1 (Scenario E fix), 2026-12-04

The sections above describe the 0.1.0 package, which is now kept in `superseded/0.1.0/` (its ZIP checksum still verifies there).

## Defect

**Report.** On the running demo (project `nhdemo`), Scenario E returned `"cases_closed_by_work_order": []` while CASE-0001 (DMA-MDP-007) stayed `assigned`.

**Investigation (read-only).** That result was correct:
- Scenario E closes **WO-8831**, which belongs to **DMA-GUL-014**.
- CASE-0001 is in DMA-MDP-007 and is linked only to WO-9012.
- No GUL-014 case existed.
- The work-order merge, the audit (status, closure time, resolution, notes, preserved `assignee_role`) and the rank refresh had all happened.

**Real defect found while tracing.** `CaseStore.sync_work_order_closures` stored a global `wo_id|closed_at` key in the case database. Cases and that key persist, but the work-order audit is in memory and starts empty after an in-memory reset or a restart. Replaying E then treated the closure as already applied, so a GUL-014 case created after a reset or restart never closed.

The live demo database held such a key, so its next reset → case → E rehearsal would have failed.

## Fix (commit `cb6ea9c`)

- The key is now per case: `case_id|wo_id|closed_at`.
- Each case closes at most once per closure, and later scenario re-scans do not add a second event.
- Old keys are ignored; nothing is migrated or deleted.

| Change | Files |
|---|---|
| Fix | `backend/neurahack/api/cases.py` |
| 3 tests | `tests/test_api.py` |
| Version 0.1.1 and image tag | `pyproject.toml`, `backend/neurahack/__init__.py`, `docker-compose.yml` |
| Docs | CHANGELOG, DECISIONS_AND_ASSUMPTIONS (D-22), REQUIREMENTS_TRACEABILITY (S-06), TEST_PLAN, PROJECT_STATUS, README (test count) |

## Results (all executed)

| Check | Result |
|---|---|
| New tests against the **old** code | 3 failed, 1 passed (the existing E test). The tests detect the defect. |
| Full suite, development venv | **49 passed, 0 failed** |
| ZIP | `git archive` of `cb6ea9c` (commit id in the ZIP comment). `unzip -t` OK. 110 files / 140 entries. Extracted folder identical to the commit (`diff -r`). Exactly the 11 files above differ from 0.1.0. No `.env`, venv or DB. |
| Fresh venv from a copy of the package | `pip check` clean; **49 passed**; `ingest all` exit 0; `validate.py` 18 PASS, 0 FAIL |
| Isolated Docker stack built from the package (`nhverify`, port 8020, own volume) | `/ready` true; `/api/status` version 0.1.1; `e2e_verify.py` **58 passed, 0 failed** |
| Over HTTP on that stack | E, then reset, then new GUL-014 case and assign, then E: the case closes (`leak_repaired`, owner kept, events create → assign → work_order_closed). B applied afterwards closes nothing more. |
| Upgrade on real data | Read-only backup of the live `nhdemo` DB (CASE-0001 plus the old global key) loaded into the isolated stack. CASE-0001 was kept unchanged; a new GUL-014 case was closed by E. |
| Originals | `Data_Pack.zip` and PDF sha256 unchanged |

**Not done.** The live `nhdemo` stack was not upgraded or changed; it still runs 0.1.0. The isolated stack and its two test volumes were removed afterwards.

## Files added or moved

| Item | Location |
|---|---|
| New submission | `03_Final_Submission/neurahack-nrw-0.1.1.zip`, `neurahack-nrw-0.1.1/`, `SHA256SUMS` |
| Previous submission (moved, unchanged) | `03_Final_Submission/superseded/0.1.0/` |
| Notes | `SUBMISSION_NOTES.md` v3; v2 kept as `SUBMISSION_NOTES.v2-0.1.0.md` |
| Backups | `02_Backups/neurahack-01_project-20261204-cb6ea9c.bundle` (`git bundle verify` okay); `02_Backups/nhdemo-case-db-snapshot-20261204T081325Z.sqlite3` (integrity ok, read-only). Both listed in `02_Backups/SHA256SUMS`, which verifies OK from the workspace root. |
