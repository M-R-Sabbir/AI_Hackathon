# Requirements traceability

**Source.** `00_Original_Materials/NeuraHack_2026___AI_Hackathon_Problem_Statement.pdf` (9 pages, sha256 `13e67fb5…d908`). "p" is the PDF page and "§" the section.

**Status values:**

- **Met**: implemented and verified by a run that actually executed.
- **Met (manual)**: verified by a manual or system check recorded in TEST_PLAN §4.
- **Partial**: implemented with a stated gap.
- **Pending**: needs official input.

## Constraints

| ID | Requirement (official wording, abridged) | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| C-01 | CPU only, GPU not required | p1 cover | numpy and scikit-learn only; no GPU code | Runs on Apple M5 CPU and in a python-slim container | Met |
| C-02 | Use Data_Pack; may extend it, documented | p1 cover, §12 p6–7 | `ingest/`, `datagen/`, `docs/DATA_NOTE.md` | test_ingest | Met |
| C-03 | Must not prove illegal use, change billing or service automatically, control valves, or show high confidence on stale or missing data | §3 p2 | `RESPONSIBLE_DESIGN.md`; WO type weight 0; P2 caps; `auto_dispatch=false` | test_safe_wording, test_scenario_c_*, test_fallback_* | Met |
| C-04 | Out of scope: production SCADA/CIS, real PII, autonomous shutoffs or billing, fraud verdicts | §5 p3 | None of these are implemented | Code review | Met |
| C-05 | Synthetic or anonymized identities only | §15 p8 | Synthetic IDs; actor strings such as `coordinator:op-1` | Demo data | Met |

## Functional (§6 p3; §1 p2)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| F-01 | Ingest ≥2 source types | §6 p3, §14 | 8 tables, GeoJSON and 2 scenario JSON types (`ingest/pipeline.py`) | test_baseline_loads_every_official_row | Met |
| F-02 | ≥2 risk pattern types with evidence (not only threshold colouring) | §6 p3, §14 | night_flow_uplift, sustained drift (CUSUM), apparent_loss_widening, billing_artifact, demand_increase, report_cluster, viral repetition, low_pressure_event, aging_open_work | test_baseline_leak_*, test_scenario_a/b/d_* | Met |
| F-03 | Ranked queue with explicit ranking factors | §6 p3, §14, §16 | `/api/queue` factors table (score, confidence, weight, contribution) and UI | test_queue_has_visible_factors_and_versions; `ui_scenarioB_DHN003.png` | Met |
| F-04 | Lower confidence or safe fallback when data is missing, late or conflicting | §6 p3 | P1, P2 and P4 rules; fallback ranker | test_scenario_c_*, test_role_down_*, test_fallback_* | Met |
| F-05 | Case workflow: assign → act → resolve/escalate with visible status | §6 p3, §16 | `api/cases.py` state machine; Cases tab | test_case_lifecycle_with_audit | Met |
| F-06 | Operator-facing application (not notebook only) | §6 p3, §14 | `static/` UI served at `/` | Screenshots; test_admin_disabled_without_token (UI served) | Met |
| F-07 | Meaningful AI/ML/NLP/statistics/optimization | §6 p3 | Robust z and CUSUM; TF-IDF dedup and union-find; multi-criteria impact; noisy-OR fusion; capacity-constrained allocation | test_intel; validation_report.json | Met |
| F-08 | Reproducible deploy, observability, resilience demo, load-test evidence | §6 p3 | See D-01 to D-04 below | | Met |
| F-09 | (Recommended) Map or ward context | §6 p3 | SVG map: 2 polygons, centroids and critical sites | `ui_map.png` | Met |
| F-10 | (Recommended) Citizen-report NLP (BN/EN) | §6 p3 | `intel/reports.py` | test_report_nlp_helpers, test_reports_without_hint_* | Met |
| F-11 | (Recommended) Bengali/Banglish alert sample | §6 p3, §8 p4 | `intel/explain.py` BN template | test_explanations_cite_evidence_and_bangla | Met |
| F-12 | (Optional) Rainfall, crew scheduling sketch, asset graph | §6 p3 | Crew allocation only; no rainfall or asset graph | n/a | Partial (optional) |
| F-13 | Rank under SLA, critical sites and crew limits | §1 p2 | R4 impact (SLA, sites) and `allocate_crews` | test_crew_limit_respected, test_crew_capacity_* | Met |
| F-14 | Reads citizen reports without mistaking a viral post for truth | §1 p2 | Dedup, clusters, viral flag, P4 | test_scenario_b_* | Met |
| F-15 | Show ownership on ≥1 high-priority case: sent to, owner, next step, status | §4 p3 | Case fields `owner`, `sent_to_crew`, `assignee_role`, `next_step`, `status` | test_case_lifecycle_with_audit; `ui_case_audit.png` | Met |
| F-16 | Users: coordinator, crew lead, NRW analyst (may simplify) | §4 p3 | "Acting as" role selector recorded in the audit actor | UI | Met (simplified) |

## Intelligence (§7 p3–4; §16)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| I-01 | ≥3 identifiable roles (module, service or stage) | §7 p3 | 4 modules: `temporal.py`, `hydraulic.py`, `reports.py`, `impact.py`; role health shown in the UI | test_four_roles_run_and_all_affect_rank | Met |
| I-02 | All roles feed a single fusion and ranking outcome; all affect rank | §7 p3, §16 | `fusion.py` | Same test (non-zero contributions) | Met |
| I-03 | Dedicated fusion policy layer handles conflict (for example, reports spike while SCADA is flat → verification first, lower hydraulic confidence) | §7 p4 | P4 reports_vs_scada and P1–P6 | test_scenario_b_report_flood_is_verification_first | Met |
| I-04 | Emits confidence or review_required | §7 p4, §16 | Both, per item | test_api, test_intel | Met |
| I-05 | Not a single global score, static colours or an unrelated chatbot | §7 p4 | Per-role scores and patterns; colours derived from confidence; no chatbot | Code review | Met |
| I-06 | (Optional) Explanation bound to stored metrics; do not invent readings | §7 p4 | Template-only; evidence fields | test_explanations_cite_evidence_and_bangla | Met |
| I-07 | Evidence for ≥3 roles and validation approach | §13.4 p7 | `ARCHITECTURE.md`; `scripts/validate.py`; `docs/evidence/validation_report.json` | validate.py exit 0 | Met |

## Decision support (§8 p4)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| X-01 | High-impact items inspectable: pattern, evidence, impact, next step, caveat | §8 p4 | Explanation block in the PDF format; detail panel | `ui_scenarioC_GUL014.png` | Met |
| X-02 | Extend the baseline and document it in the data note | §8 p4, §12 | `DATA_NOTE.md` | test_original_rows_unchanged_and_generated_rows_labelled | Met |
| X-03 | Show where signals disagree, alternatives considered, what humans decide | §8 p4 | `conflicts`, `alternatives`, `human_decisions` | UI screenshots; test_api detail | Met |

## Scenarios (§9 p4–5)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| S-01 | Import scenario files via CLI, API or file watcher (documented) | §9 p4 | CLI `neurahack-ingest scenario`; API `POST /api/scenarios/{id}/apply` | test_scenarios_b_and_c_over_http | Met |
| S-02 | A: distinguish artifact vs physical loss; adjust confidence | §9 p5 | P3; meter_review | test_scenario_a_*; validate.py | Met |
| S-03 | B: report-driven suspicion, verification first, dedup | §9 p5 | R3 and P4 | test_scenario_b_*; Docker check | Met |
| S-04 | C: degraded mode, timestamps, no false high certainty; apply status and last_live_at; keep last readings with their original timestamps; overlay timestamp = when flags apply | §9 p5 | `apply_pressure_feed_status`; P2 | test_scenario_c_keeps_last_readings_*, test_scenario_c_stale_* | Met |
| S-05 | D: multi-cause narrative | §9 p5 | P5 | test_scenario_d_multi_cause | Met |
| S-06 | E: merge WO by wo_id, preserve owner, audit status, closure time, resolution and notes; ingest the normalize CSV; case closed in audit; rank refresh | §9 p5 | `apply_work_order_update`; `CaseStore.sync_work_order_closures` | test_scenario_e_merges_*, test_scenario_e_closes_case_*, test_scenario_e_replayed_after_reset_*, test_scenario_e_closes_each_case_once_*, test_scenario_e_after_restart_* | Met |
| S-07 | Prepare both B and C; ties may replay B+C on the same baseline | §9 p4 | Reset, then apply in sequence | test_b_and_c_together_*; `DEMO_SCRIPT.md` | Met |
| S-08 | ≥2 end-to-end flows: detect → explain → prioritize → assign → monitor → recover | §9 p5 | GUL-014 (C, then case, then E closure) and DHN-003 (B, then case, then resolve) | test_scenario_e_closes_case_*; `DEMO_SCRIPT.md` §2–3 | Met (manual rehearsal script) |

## Resilience (§10 p5; §16)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| R-01 | Model service unavailable → fallback ranker and manual review flag | §10 | `fallback_rank`; admin toggle | test_fallback_*, test_resilience_toggles; Docker check | Met |
| R-02 | Invalid ingest → reject and log | §10 | Ingest rejections and JSONL logs | test_invalid_ingest_*; API test | Met |
| R-03 | Low confidence → human review; no auto-dispatch | §10 | `review_required`; review note required to assign; `auto_dispatch=false` | test_review_required_case_needs_human_review_note | Met |
| R-04 | DB or cache issue → retry, cached snapshot or degraded read-only UI | §10 | Queue served from memory; cases 503 read-only; banner | test_resilience_toggles; Docker check | Met |
| R-05 | One role down → fuse the remaining roles, surface the gap | §10 | Engine isolation; P1 | test_role_down_*, test_role_exception_is_isolated | Met |
| R-06 | Per-DMA degraded mode on stale data | §16 | Item `mode=degraded` per DMA | test_scenario_c_* | Met |

## Deployment and testing (§11 p6)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| D-01 | Reproducible launch with one documented command; prerequisites, how to load the Data_Pack, how to confirm health | §11 | `docker compose up --build`; README | Docker run on this machine; clean-clone `--no-cache` build and run | Met (second machine: pending, PC-04) |
| D-02 | Health and logs or metrics (API, ingest, intelligence workers); fusion and case events logged | §11 | `/health`, `/ready`, `/metrics`, JSON logs; `OBSERVABILITY.md` | test_health_ready_metrics; Docker logs | Met |
| D-03 | Load test one meaningful path; report latency and errors at modest concurrency | §11 | `scripts/loadtest.py`; `LOAD_TEST_REPORT.md` | Evidence JSON | Met (levels provisional, PC-03) |
| D-04 | No hard-coded secrets; validate input; redact PII in logs | §11 | `.env` token; Pydantic and schema validation; log scrubbing | test_input_validation, test_rejection_logs_redact_*, test_json_formatter_* | Met |
| D-05 | (Recommended) CI/CD, Prometheus/Grafana | §11 | Prometheus and Grafana in a compose profile. No CI pipeline (no remote repository authorised). | `grafana_dashboard.png` | Partial (no CI) |

## Data pack responsibilities (§12 p6–7)

| ID | Requirement | Source | Implementation | Verification | Status |
|---|---|---|---|---|---|
| P-01 | Load the 8 baseline files and the GeoJSON | §12.1 | `load_baseline` | test_baseline_loads_every_official_row | Met |
| P-02 | Run invalid_ingest.csv separately: invalid timestamps, unknown DMA IDs | §12.1 | `run_invalid_ingest_test`; `/api/ingest-test/invalid` | test_invalid_ingest_rejects_* | Met |
| P-03 | Optional holdout as a partial input to a documented test | §12.1 | `load_holdout` (copy) | test_holdout_runs_on_a_copy; validate.py | Met |
| P-04 | Ingest matches schemas; document extensions | §12.2 | Official schemas used as is; extensions in `DATA_CATALOG.md` | test_ingest | Met |
| P-05 | Extend history; keep originals unchanged; mark generated rows | §12.3 | `datagen/history.py` | test_original_rows_unchanged_and_generated_rows_labelled | Met |
| P-06 | Data note (required) | §12.4 | `docs/DATA_NOTE.md` | Document | Met |
| P-07 | ground_truth_tag offline only | §12 CSV conventions | `validation_labels` | test_ground_truth_*; leakage check | Met |
| P-08 | Measure change against each DMA's own baseline | §12 | R1 per-DMA baseline | Code review | Met |
| P-09 | Handle the known quirks | §12 p7 | See the `DATA_NOTE.md` §5 table | test_quirks_normalised and others | Met |

## Deliverables (§13 p7–8)

| ID | Deliverable | Location | Status |
|---|---|---|---|
| DL-1 | Working end-to-end application | `backend/`, Docker | Met |
| DL-2 | Setup and deployment instructions | `README.md` | Met |
| DL-3 | Architecture diagram: ingest → roles → fusion → app → monitoring | `ARCHITECTURE.md` §1 | Met |
| DL-4 | Evidence for ≥3 roles and validation approach | `ARCHITECTURE.md`; `docs/evidence/validation_report.json`; tests | Met |
| DL-5 | Operator UI: queue, map, cases, explanations | `static/`; `docs/evidence/ui_*.png` | Met |
| DL-6 | Data note and responsible-design note | `docs/DATA_NOTE.md`, `docs/RESPONSIBLE_DESIGN.md` | Met |
| DL-7 | Observability evidence | `docs/OBSERVABILITY.md`, `grafana_dashboard.png` | Met |
| DL-8 | Resilience demonstration | `docs/DEMO_SCRIPT.md` §5; tests | Met |
| DL-9 | Load-test method and results | `docs/LOAD_TEST_REPORT.md` | Met |
| DL-10 | Live demonstration ready | `docs/DEMO_SCRIPT.md` | Met (rehearsal by the team pending) |
| DL-R | (Recommended) Automated ingest tests; model/policy version in the API; case audit export | tests; `/api/status`; `/api/audit/export.csv` | Met |
| DL-S | Submission format and deadline | n/a | **Pending (PC-01, PC-02)** |

## Pre-demo checklist (§14 p8)

| Item | Status |
|---|---|
| ≥2 ingest source types | Met |
| ≥3 roles named and demonstrated | Met |
| Fusion shown on conflicting or multi-role signals | Met (P4 in B, P5 in D, P2 in C) |
| Ranked queue with visible factors | Met |
| ≥2 risk pattern types with evidence | Met |
| Case: owner, status, ≥1 transition | Met |
| Stale or missing data handled safely (rehearse C) | Met (rehearsal by the team pending) |
| Report flood without over-certainty (rehearse B) | Met (rehearsal by the team pending) |
| Deploy works on a clean machine | Partially verified: clean clone and no-cache build on the same host; second machine pending (PC-04) |
| Architecture diagram and load-test results with latency and errors | Met |
| Operator-facing app | Met |
| Safe language; no theft-proof claims | Met |
| Resilience and load-test evidence available | Met |

## Guardrails (§15 p8)

| Item | Status |
|---|---|
| Synthetic identities | Met |
| Wording: suspected loss, needs verification, unusual pattern | Met (test_safe_wording) |
| No punitive automation; LLM text cites evidence (no LLM used) | Met |
| Document false positives and limitations honestly | Met (`RESPONSIBLE_DESIGN.md`, `DATA_NOTE.md`, `LOAD_TEST_REPORT.md`) |
