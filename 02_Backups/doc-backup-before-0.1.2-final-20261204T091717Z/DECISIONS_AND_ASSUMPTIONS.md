# Decisions and assumptions

Every entry has one of these labels:

- **Official requirement (OR)**: stated in the PDF; section cited.
- **Engineering decision (ED)**: our choice; reversible; reason given.
- **Provisional assumption (PA)**: a belief we act on but cannot confirm from the official sources.
- **Pending confirmation (PC)**: open, needs an official answer.

## Pending confirmation

| ID | Item | Current handling |
|---|---|---|
| PC-01 | Submission format (repo link, ZIP, upload portal?) | Unknown. `03_Final_Submission/` holds a self-contained copy plus a git bundle so that any format can be produced. |
| PC-02 | Submission deadline | Unknown; not stated in the PDF. |
| PC-03 | Official load-test thresholds or concurrency | The PDF says only "modest concurrency". 10/25/50 users are provisional (PA-01). |
| PC-04 | Whether judges run the demo on our machine or a clean machine | Clean git clone + `--no-cache` build verified on this host; a second machine is untested (TEST_PLAN §5). |

## Engineering decisions

| ID | Decision | Reason | Alternatives considered |
|---|---|---|---|
| D-01 | Python 3.14, FastAPI, a single service | Fast to build; the official JSON Schemas are validated natively with `jsonschema`; CPU only | Node, or a microservice split (unnecessary for the scope) |
| D-02 | Work on an extracted copy in `data/Data_Pack/`; originals are never touched | OR: preserve originals. Checksums are verified at audit. | |
| D-03 | Strict RFC 3339 with seconds; non-UTC offsets rejected | OR §12: "All timestamps are UTC (Z)" | Accepting offsets and converting them would hide data problems |
| D-04 | Every input row has exactly one outcome: accepted, updated, rejected (with reasons) or identical duplicate. A conflicting re-delivery under an existing key is rejected as `duplicate_key_conflict`, except for scenario merges, which are explicit updates. | "Do not silently discard"; auditability | Last-write-wins (silent data loss) |
| D-05 | An unknown `dma_id` is rejected. An unknown `dma_id_hint` on a report is cleared with a warning and the report is mapped through the gazetteer. | OR §12.1 rejects DMA IDs absent from master; a hint is only a hint | |
| D-06 | `ground_truth_tag` is moved out of records into `validation_labels` | OR §12: never feed it into ranking | Dropping it (would lose the validation ability) |
| D-07 | **Data clock**: "now" is the latest event time in the ingested data, not wall-clock time | The data is from 2025. Wall-clock time would mark every feed stale by about a year. | Wall clock (meaningless for a replay) |
| D-08 | Generated history: 35 days × 8 DMAs, seeded, "normal" only (see `docs/DATA_NOTE.md`) | OR §12.3 | Public data (none found at DMA level) |
| D-09 | Temporal baseline: 28 days ending 7 days before the latest day; robust z (median/MAD); CUSUM k=0.5, h=5 | Robust to the event days themselves; matches the PDF's "28d baseline" example | STL or isolation forest (too little history to justify them) |
| D-10 | Report dedup: explicit `duplicate_of` or char_wb 2–4 TF-IDF cosine ≥ 0.75 within 2 h, then union-find clustering; 6 h report window | Handles Bangla, Banglish and English without a language model; CPU only | Sentence embeddings (heavy, and no BN model offline) |
| D-11 | Fusion: noisy-OR suspicion × impact multiplier; policy rules P1–P6; confidence cap 0.85, with caps applied last | Explicit, inspectable, and every role affects rank; meets OR §7 conflict handling | Learned stacker (no labels to train on) |
| D-12 | One uvicorn worker; scenario state in memory; cases in SQLite (WAL) on a volume | Scenario replay must be deterministic and resettable; SQLite needs no extra service | Postgres (planned in the draft, dropped for simplicity; the DB-outage demo works via the toggle) |
| D-13 | No LLM. Explanations are EN and BN templates bound to evidence fields. | OR §7 lets explanations be "Template or RAG/LLM"; §15 requires LLM text to cite evidence. Templates cannot invent readings and need no external API. | LLM (rejected: cost, non-determinism, external dependency) |
| D-14 | Admin and demo actions are gated by the `X-Admin-Token` header from `.env`; if it is unset they are disabled | OR §11: no hard-coded secrets | Full auth (out of scope for a prototype) |
| D-15 | Scenario E closes the linked active case (event `work_order_closed`), preserving the case owner | OR §9 E: "Case closed in audit; rank refresh" | Manual close only |
| D-16 | Crew suggestions respect `max_jobs_per_shift`, availability and crews already held by cases. Assignment re-checks capacity. | OR §1: "crew limits" | Optimiser (unnecessary for 5 crews) |
| D-17 | The UI is static vanilla JS with an SVG map and no CDN | Works offline at the venue; no build chain | Leaflet or React (needs a CDN or a bundler) |
| D-18 | Prometheus and Grafana run in a compose profile (`--profile monitoring`); the app runs alone by default | OR §11 recommends them; keeps the minimal launch light | |
| D-19 | Load generator is a Python asyncio + httpx script, cross-checked with ApacheBench | k6 is not installed; no new tool downloads needed | k6 via Docker |
| D-20 | Hot read endpoints are `async def`. The measured effect was negligible; kept because it is simpler at runtime. | See LOAD_TEST_REPORT §3 | |
| D-21 | Project folder is `01_project` (lowercase), kept as found | Do not rename user folders | |
| D-22 | Scenario E closure sync is de-duplicated per case (`case_id\|wo_id\|closed_at`), not per work order. Old `wo_id\|closed_at` keys are left in place and ignored. | The work-order audit is in memory and restarts empty after a reset or restart, but cases persist; a global key blocked closing a case created later (bug found in final verification, fixed in 0.1.1) | Clear the keys on reset (does not cover restarts) |

## Provisional assumptions

| ID | Assumption | Impact if wrong |
|---|---|---|
| PA-01 | 10/25/50 concurrent users is "modest concurrency" | Re-run `scripts/loadtest.py --levels …` with the official numbers |
| PA-02 | The earliest official metric row per DMA is "normal" (Data_Pack README supports this) | Generated baselines would be biased |
| PA-03 | Impact weights: critical sites 0.35, population 0.25, excess loss 0.25, SLA 0.15 | Ranking order between near-equal DMAs could change. Weights are visible in the factors table. |
| PA-04 | Role weights in noisy-OR: temporal 0.9, hydraulic 0.6, reports 0.5 | As above; visible per item |
| PA-05 | Confidence bands: high ≥ 0.70, medium ≥ 0.45 | Affects `review_required`; visible per item |
| PA-06 | The 6 h report window matches the PDF example ("7 reports in 6h") | |
| PA-07 | A pressure feed is stale when its delay exceeds what the scenario file declares; we use the supplied `status` | OR §9 C says "apply each sensor's supplied status" |
