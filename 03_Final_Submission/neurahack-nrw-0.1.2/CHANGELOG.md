# Changelog

## Unreleased (documentation only)

### Changed

- `docs/DEMO_SCRIPT.md` is now safe for the live grand-final demo:
  - It no longer tells the presenter to reset with "also clear cases" or `reset_cases=true`. Reset now keeps cases and audit history, and a "never do this" table was added.
  - Every compose command for the demo uses `-p nhdemo`.
  - A new section 4 gives a verified Scenario E sequence: create a GUL-014 case, assign an owner and CREW-N1, apply E, then check the closure, audit history, CSV export and rank refresh.
- No application code changed.

## 0.1.1 (2026-12-04)

### Fixed

- **Scenario E did not close a case after a reset or restart.** The closure sync remembered a closure as `wo_id|closed_at` in the case database. Cases and that record survive an in-memory reset (without "also clear cases") and a restart, but the work-order audit does not. So when E was replayed, the closure was treated as already applied and a newly created GUL-014 case stayed open (`cases_closed_by_work_order: []`). The key is now `case_id|wo_id|closed_at`: each case closes once per closure, and a case created later can still close. Existing databases need no migration; old keys are ignored and nothing is deleted.
- Three regression tests in `tests/test_api.py` (49 tests in total).

## 0.1.0 (2026-12-04)

### Ingestion (commit b7423a3)

- Schema-driven ingestion against the official JSON Schemas (draft 2020-12) with strict UTC timestamps.
- Every row is accounted for: accepted, updated, rejected with reason codes, or identical duplicate.
- Lineage on every row. `ground_truth_tag` is moved out of the records into validation labels.
- Data quirks handled: pipe-separated flags, literal `null`, missing newline, reports without a hint.
- Scenario replay A–E, including the C overlay semantics and the E work-order merge with an audit entry.
- Official `invalid_ingest.csv` test (6 of 6 rejected) and holdout test on a copy.
- Generated 35-day history (280 rows, seeded, labelled `origin=generated`).
- JSON logs with PII redaction; quality reports (JSON and Markdown); `neurahack-ingest` CLI.

### Intelligence, API and UI (commit a53c173)

- Four roles: temporal (robust z and CUSUM), hydraulic (pressure, feed state, work-order age), citizen reports (TF-IDF dedup, clustering, gazetteer, BN/EN/Banglish) and impact (multi-criteria).
- Fusion policy P1–P6 with confidence caps, `review_required` and no auto-dispatch. Fallback ranker.
- Capacity-aware crew suggestions. EN and BN template explanations bound to evidence.
- FastAPI service: queue, evidence, cases (SQLite, append-only audit, CSV export), scenarios, admin toggles, `/health`, `/ready`, `/metrics`.
- Static operator UI: queue and detail, SVG map, cases, data and scenarios, system and resilience.

### Deployment, observability and load (commit e087425)

- Dockerfile (non-root, healthcheck) and docker compose with an optional Prometheus and Grafana profile.
- Load tester with measured results (local and Docker), cross-checked with ApacheBench.
- **Fix:** a crew already held by an active case was counted twice in the suggestions.

### Documentation and validation (commit aebc7b2 and later)

- Complete document set (see README).
- `scripts/validate.py` for offline label, scenario and leakage checks.
