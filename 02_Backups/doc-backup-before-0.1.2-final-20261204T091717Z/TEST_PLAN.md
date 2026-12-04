# Test plan and results

The results recorded here are from runs actually executed on 2026-12-04 (Apple M5, macOS 27.2.1, Python 3.14.7). Re-run any of them with the commands shown.

## 1. Automated tests (`pytest`)

```bash
.venv/bin/python -m pytest -q        # result: 49 passed (1 deprecation warning from starlette TestClient)
```

| File | Tests | Covers (PDF section) |
|---|---:|---|
| `tests/test_ingest.py` | 17 | Baseline load (every row accounted for); originals unchanged and generated rows labelled (§12.3); ground truth split out (§12); quirks (§12); invalid_ingest gives 6 of 6 rejections with the expected reason codes (§12.1); missing file; bad encoding and missing column; identical vs conflicting duplicates; malformed and non-UTC rows; PII redaction in logs (§11); scenario C keeps the last readings and their timestamps (§9); scenario E merge and audit (§9); B and B+C; idempotency; reproducibility (digest); holdout on a copy (§12.1) |
| `tests/test_intel.py` | 17 | Four roles run and all affect rank (§7, §16); ground truth never reaches ranking; expected behaviour for scenarios A, B, C, D, E and B+C (§9); crew limit (§1); role down gives a fused gap (§10); role exception isolated; fallback ranker (§10); explanations cite evidence, plus Bangla (§8); safe wording (§15); NLP helpers; gazetteer mapping |
| `tests/test_api.py` | 15 | Health, ready and metrics (§11); queue factors and versions (§13 recommended); case lifecycle and audit CSV (§6, §13); review-note requirement (§10); crew capacity and busy crew; crew held by a case is not double-allocated; scenario E closes the case and refreshes the rank (§9); E replayed after an in-memory reset or a restart still closes a newly linked case, each case closes once only, and a 0.1.0 database is handled (regression, 0.1.1); B and C over HTTP with the admin token; invalid ingest and upload validation (§10, §11); resilience toggles: role down, fallback, DB outage (§10); input validation (§11); admin disabled without a token |

## 2. Ingest CLI end-to-end

```bash
.venv/bin/python -m neurahack.ingest --quiet all     # exit 0
```

The run writes `data/processed/summary.json`. Results:

| Run | Result |
|---|---|
| Baseline | 337 rows read: 57 official + 280 generated, all accepted, 0 rejected |
| invalid_ingest test | Passed: 6 of 6 rejected, store unchanged |
| Scenarios A, B, C, D, E and B+C | Status ok |
| Holdout | 2 rows accepted on a copy |
| Reproducibility | Repeated runs give byte-identical outputs (excluding the manifest timestamp and logs) |

## 3. Offline validation (`scripts/validate.py`)

```bash
.venv/bin/python scripts/validate.py --out docs/evidence/validation_report.json    # exit 0
```

| Check | Result |
|---|---|
| Label checks | 10 of 10 pass. Temporal role, point in time, vs `ground_truth_tag`: 5 physical_leak_onset, 2 billing_batch_artifact, 2 heat_demand_surge, 1 ok |
| Scenario expectations | 7 of 7 pass (baseline, A, B, C, D, E, B+C) |
| Leakage check | Ranking is identical with all labels removed |

Exact label composition (from the report): 5 baseline rows, 2 holdout rows (1 leak, 1 `ok` negative control), 1 scenario A row and 2 scenario D rows.

**Caveat.** This is a sanity check on 10 labels, not an accuracy estimate. The scenario D heat-surge row also shows loss patterns because the leak persists, and the check passes on the demand flag alone. See `docs/DATA_NOTE.md` for the circularity limitation.

## 4. Manual and system checks performed

| Check | How | Result |
|---|---|---|
| Live server smoke test | uvicorn plus curl: health, ready, queue, UI and static files, scenario C, metrics, reset | All 200; C gave degraded mode with GUL-014 at 0.45 and MDP-007 at 0.35 |
| UI rendering | Headless Chrome screenshots (`docs/evidence/ui_*.png`) | Queue, detail (B and C), case audit, map and data-quality views render; one layout defect (map scale) fixed and re-checked |
| Docker build and launch | `docker compose --profile monitoring up -d --build` | App healthy; Prometheus target `up`; Grafana dashboard provisioned |
| Scenarios in Docker | B, then C, via the API | B+C top 3 as expected: GUL-014 40.8/0.45, MDP-007 34.3/0.35, DHN-003 13.1/0.5, all review required |
| Resilience in Docker | Fusion down, case-DB down, no token | Fallback with every item review required; cases 503 and queue 200; 401 without a token |
| Restart persistence | `docker compose restart app` | Healthy after 6 s; CASE-0001 persisted; scenarios reset to baseline |
| Load test | `scripts/loadtest.py` and ApacheBench at 10, 25 and 50 | 0 errors; see `docs/LOAD_TEST_REPORT.md` |
| Secret scan | `git diff --cached` checked for `.env` and the token value before each commit | Nothing found |
| Clean-clone deploy | `git clone` to an empty dir, new `.env`, `docker compose build --no-cache`, `up` on port 8010; fresh venv with `pip install -c requirements.lock -e .[dev]` | Healthy in 6 s; scenario C correct; 46 tests passed; `ingest all` exit 0; validate.py all pass; working tree clean afterwards |
| Original materials | sha256 of `Data_Pack.zip` and the PDF | Unchanged (values in `PROJECT_STATUS.md`) |

## 5. Not verified (honest gaps)

- **Clean machine.** Verified from a clean git clone with a no-cache build on the *same* host (TEST_PLAN §4). A second physical machine has not been tested (PC-04).
- **Kubernetes.** No manifests; compose was chosen, which the PDF accepts (§11).
- **Write load.** Writes (case actions) were not load-tested.
- **Browsers.** Only headless Chrome was used; there was no cross-browser testing.
- **Accessibility.** Not audited beyond semantic HTML and colour plus text labels.
