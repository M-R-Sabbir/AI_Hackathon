# Project status

Last updated: 2026-12-04

## Current phase

Phase 13, final audit and submission preparation. Build, test, deploy and documentation are complete.

## Completed

| Phase | Outcome |
|---|---|
| 0 Workspace verification | Originals inventoried; checksums recorded (below) |
| 1 Requirements | `REQUIREMENTS_TRACEABILITY.md`: every PDF requirement mapped to code and verification |
| 2 Data audit | `DATA_CATALOG.md`; Data_Pack extracted unchanged to `data/Data_Pack/` |
| 3 Architecture | `ARCHITECTURE.md`: diagram and components; the draft plan is marked superseded |
| 4 Foundation | Venv, pinned `requirements.lock`, `.gitignore`, `.env.example`, JSON logging, pytest |
| 5 Ingestion | Schema-driven validation, rejections with reasons, lineage, scenario replay A–E, invalid test, holdout, generated history |
| 6 Intelligence and fusion | 4 roles, fusion policy P1–P6, fallback ranker, crew allocation, EN/BN explanations |
| 7 Operator app and cases | FastAPI and static UI (queue, map, cases, data, system); SQLite case workflow with append-only audit and CSV export |
| 8 Scenario replay | CLI and API; B, C and B+C verified locally and in Docker |
| 9 Testing and resilience | 49 automated tests; role down, fallback, DB outage, invalid ingest, restart |
| 10 Load tests | 10/25/50 users (provisional), local and Docker, ApacheBench cross-check; 0 errors |
| 11 Deploy and observability | Dockerfile, compose, Prometheus and Grafana profile; clean-clone no-cache build verified |
| 12 Docs and demo | Data note, responsible design, load-test report, observability, demo script, troubleshooting |

## Actual test results (all executed on 2026-12-04)

| Check | Result |
|---|---|
| pytest | **49 passed** in 0.1.1 (46 in 0.1.0, dev venv and fresh clean-clone venv) |
| `neurahack.ingest all` | Exit 0. Baseline 337/337 accepted (57 official + 280 generated). invalid_ingest 6/6 rejected. Scenarios A–E and B+C ok. Holdout ok. |
| `scripts/validate.py` | 10/10 label checks, 7/7 scenario checks, leakage check passed (`docs/evidence/validation_report.json`) |
| Docker | App healthy; Prometheus target up; Grafana dashboard provisioned; restart keeps cases |
| Load (mixed workload, local) | p95 13.9 / 101.4 / 168.1 ms at 10 / 25 / 50 users, 0 errors (generator-bound above 10 users) |
| Load (ApacheBench, `/api/queue`, local) | About 1,650–1,720 req/s; p95 6 / 15 / 30 ms; 0 failed |
| Load (Docker) | 0 errors at every level; details in `docs/LOAD_TEST_REPORT.md` |

## In progress

Final copy to `03_Final_Submission/` and backup to `02_Backups/`.

## Remaining

- The team should rehearse the live demo (`docs/DEMO_SCRIPT.md`) for both B and C.
- Optionally, test deployment on a second machine.

## Defects and blockers

- No open defects.
- No blockers. The Docker daemon was started once during the session.

**Fixed during the build:**

- The P6 boost was applied after the degraded cap.
- The viral-repetition threshold was raised to 5 reports.
- Drift persisted after repair; it now requires z ≥ 3.
- Crews held by cases were double-allocated.
- A tautological test assertion was removed.
- Map scaling was corrected.
- 0.1.1: Scenario E did not close a case created after an in-memory reset or a restart, because the closure de-duplication key was global per work order and persisted while the work-order audit did not. The key is now per case.

## Pending confirmations (need organiser input)

| ID | Item |
|---|---|
| PC-01 | Submission format |
| PC-02 | Submission deadline |
| PC-03 | Official load-test thresholds; 10/25/50 are provisional |
| PC-04 | Whether judges use a clean machine; a second machine is untested |

## Original materials integrity (sha256, verified 2026-12-04)

| File | sha256 |
|---|---|
| `00_Original_Materials/Data_Pack.zip` | `99130d2d3519fb9639084c9ba8d3fd4ea1bdf6a6272268bff91acb3becb75a9a` |
| `00_Original_Materials/NeuraHack_2026___AI_Hackathon_Problem_Statement.pdf` | `13e67fb5dfbe637a5cd1971726fd2613fe1dc9e8a956a32ee96bd05b2629d908` |

## Next action

1. Rehearse the demo.
2. Confirm PC-01 and PC-02 with the organisers.
3. Submit from `03_Final_Submission/`.
