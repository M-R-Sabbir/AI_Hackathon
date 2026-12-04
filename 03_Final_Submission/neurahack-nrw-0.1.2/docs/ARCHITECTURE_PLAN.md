> **SUPERSEDED (2026-12-04).** This was the pre-implementation draft. The built system differs: SQLite instead of
> Postgres (D-12), SVG map instead of Leaflet (D-17), Python + ApacheBench load tests instead of k6 (D-19), four roles
> (impact added). See `../ARCHITECTURE.md` and `../DECISIONS_AND_ASSUMPTIONS.md`. Kept for history only.

# NeuraHack 2026 — Architecture Plan (draft for approval)

Status: **DRAFT — no implementation yet.** Section references (§) point to the official
problem statement PDF in `00_Original_Materials/`.

## 1. Guiding constraints (from the PDF)

- CPU only, 7-hour final, no simulator (§ cover page).
- Must not: prove illegal use, change billing/service, control valves, show high
  confidence on stale/missing data (§3).
- `ground_truth_tag` is for offline validation only — never an input to ranking (§12).
- Wording: "suspected loss", "needs verification", "unusual pattern" (§15).
- Engineering time goes to the command platform and fusion, not hydraulics (§12).

## 2. Proposed stack (needs confirmation)

| Concern | Choice | Why |
|---|---|---|
| Backend API | Python 3.12 + FastAPI + Pydantic | Schema validation built in; fast to build |
| Intelligence | pandas, numpy, scikit-learn (CPU) | Meets "meaningful ML/stats" without GPU |
| Storage | PostgreSQL (compose service) | Real DB so the "DB issue → cached snapshot" resilience case is demonstrable |
| Snapshot cache | In-process last-good ranking snapshot | Degraded read-only UI when DB is down |
| Operator UI | Single-page app served by the API (HTML + JS + Leaflet map) | No separate build chain; works offline-ish |
| Observability | `/health`, `/ready`, Prometheus `/metrics`, JSON logs; Prometheus + Grafana in compose | §11 recommends Prometheus/Grafana-style tooling |
| Load test | k6 run via its Docker image (no local install) | Reports p50/p95/p99 latency and error rate |
| Deploy | `docker compose up` | §11 minimum; one command |
| Tests | pytest (ingest + scenario + fusion tests) | §13 recommends automated ingest tests |
| Explanations | Deterministic EN + BN templates citing stored evidence fields | §7/§15: no invented readings; no external LLM dependency |

## 3. Data flow

```
 Data_Pack/samples ─┐                       ┌─────────────────────────────┐
 Data_Pack/scenarios┼─► INGEST ─► Postgres ─┤ R1 Temporal / NRW anomaly   │
 generated history ─┘  (validate,           │ R2 Hydraulic / stress       ├─► FUSION POLICY ─► RANKER ─► Ranked queue
                        reject+log)         │ R3 Citizen-report NLP       │   (conflict,     (impact +     + cases + audit
                                            └─────────────────────────────┘    confidence,    crew limits)     │
                                                                               review_required)                ▼
                                          Prometheus ◄── /metrics, JSON logs ◄──────────────────────── Operator UI
```

## 4. Ingest layer

- One loader per schema; CSV → Pydantic model → DB. `data_quality_flags` split on `|`.
- Normalise known quirks (§12): literal `null` → NULL; blank lat/lon → NULL;
  Bangla digits → ASCII for matching.
- Rejected rows go to an `ingest_rejections` table + structured log line
  (file, row number, reason). `invalid_ingest.csv` must yield 6/6 rejections:
  negative value, bad timestamp, unknown DMA, unknown flag, non-numeric value, empty DMA.
- Entry points: CLI (`ingest baseline`, `ingest scenario <A..E>`) and an API
  endpoint calling the same code.
- Scenario-specific rules:
  - **C:** apply sensor `feed_status`/`last_live_at`; overlay rows carry flags only —
    keep last known metric values and their original `ts`; the overlay `ts` records
    when the flags apply.
  - **E:** merge `work_order_update.json` by `wo_id`, keep owner, write status change,
    `closed_at`, `resolution_code`, `notes` to audit; ingest normalize row; re-rank.

## 5. Extended history (data note required)

- Deterministic generator (fixed seed) creates ≥28 days per DMA **before** the
  earliest original row, anchored to each DMA's original levels.
- Weekly pattern + small noise; no leaks injected into the baseline window.
- Every generated row carries `source = generated` (a documented schema extension);
  original rows are never altered.
- Same generator documented for any injected events (leak onset, billing artifact,
  report clusters, stale flags), as allowed by §12.5.

## 6. Intelligence roles (each a separate, identifiable module)

**R1 — Temporal / NRW anomaly** (`roles/temporal.py`)
- Per-DMA baseline from the extended history: median + MAD of night flow and of
  apparent loss (`inflow_kl − metered_consumption_kl`).
- One-sided CUSUM on night flow for sustained drift; robust z-score for jumps.
- Pattern classifier (rule + evidence) distinguishing:
  - *physical-loss pattern*: night flow ↑ and apparent loss ↑;
  - *billing artifact*: consumption ↑, inflow flat, apparent loss < 0 (and/or `billing_batch` flag);
  - *demand surge*: consumption and inflow ↑ together, night flow flat.
- Output: anomaly score, pattern type(s), evidence (% vs baseline, days of drift), data freshness.

**R2 — Hydraulic / stress** (`roles/hydraulic.py`)
- Inputs: pressure events (severity, kPa, open/closed), sensor feed status,
  work-order age and SLA hours remaining.
- Hybrid score: rules + weights, with a confidence that drops to "low" when the
  feed is stale/offline.
- Output: stress score, evidence, feed status + `last_live_at`.

**R3 — Citizen reports NLP** (`roles/reports.py`)
- Text normalisation (Bangla/Banglish/English), gazetteer alias matching → DMA;
  unmatched or ambiguous text (e.g. "Mirpur" alone) → `needs_review`, not a guess.
- Dedup: explicit `duplicate_of` plus char n-gram TF-IDF cosine within a time window.
- Output: raw count, **unique-incident count**, channel mix (social discounted),
  cluster evidence, mapping confidence.

**R4 — Impact ranker** (`roles/impact.py`)
- Multi-criteria impact: estimated loss band (kL/day above baseline), critical sites
  in DMA, population, SLA pressure.
- Crew-constrained recommendation: match available crew type/shift/capacity
  (e.g. only `CREW-N1` available on 2025-12-01 evening, max 2 jobs).

**R5 — Explanation (optional)** (`roles/explain.py`)
- Template text in English and Bangla built only from stored evidence fields.

## 7. Fusion policy (`fusion/policy.py`, versioned)

- Combines R1–R4 into: `priority_score`, `confidence` (0–1 + band), `review_required`,
  `recommended_next_step`, `conflicts[]`, `alternatives[]`, `caveats[]`.
- Example rules (all logged as fusion events):
  - Reports spike + SCADA flat → *verification-first*, lower hydraulic confidence (Scenario B).
  - Stale/offline feed → confidence capped, `review_required = true`, rank frozen with
    timestamp, caveat shown (Scenario C).
  - Billing artifact → down-weight physical-loss hypothesis, recommend meter/billing
    review (Scenario A).
  - Physical loss + demand surge → multi-cause narrative (Scenario D).
  - A role unavailable → fuse remaining roles, mark the gap, lower confidence.
- Low confidence never auto-dispatches; the UI only recommends.
- **Fallback ranker:** simple transparent rules (SLA, critical sites, report count) used
  if the fusion/intelligence path fails; items flagged for manual review.

## 8. Case workflow

- States: `open → assigned → acknowledged → in_progress → resolved/closed`, plus `escalated`.
- Each case has owner, sent-to crew/role, next step, status, linked work orders.
- Append-only audit table (who, when, from→to, note); CSV export endpoint.

## 9. Operator UI

- Ranked queue with visible factor breakdown, confidence badge, `review_required` flag.
- Case detail: pattern, evidence, impact, next step, caveats, conflicts, alternatives,
  "what humans must decide", EN/BN explanation.
- Map (Leaflet): polygons for the 2 DMAs that have them, centroid markers for the rest,
  critical sites.
- System status banner: per-DMA feed status, ingest status, role health, degraded mode.
- Case actions: assign, acknowledge, escalate, close.

## 10. Observability & resilience

- `/health` (liveness), `/ready` (DB + roles), `/metrics` (request latency, ingest
  accepted/rejected, role run time/failures, fusion decisions, case transitions).
- JSON logs with PII redaction (report text, lat/lon truncated in logs).
- Model/policy version returned in every ranking response.
- Resilience demos: invalid ingest (reject+log), role-down toggle, fusion failure →
  fallback ranker, DB stopped → cached read-only snapshot.

## 11. Validation

- pytest: each loader, each `invalid_ingest.csv` rejection, Scenarios A–E expected behaviour.
- Offline evaluation against `ground_truth_tag` and `holdout_injection.csv`
  (kept out of the ranking path).
- k6 load test on `GET /api/queue` at modest concurrency; report p50/p95/p99 + errors.

## 12. Proposed repo layout

```
01_project/
  data/Data_Pack/        # pristine copy of the official pack (never edited)
  data/generated/        # labelled generated history
  backend/               # FastAPI app, ingest, roles/, fusion/, cases/
  frontend/              # static operator UI
  tests/
  loadtest/              # k6 script + results
  deploy/                # compose, prometheus, grafana provisioning
  docs/                  # architecture, data note, responsible-design note, runbook
```

## 13. Build order (fits a 7-hour window; scenarios B and C first)

1. Ingest + validation + rejection logging; generated history.
2. R1, R2, R3 roles with unit tests.
3. Fusion policy + fallback ranker + R4 impact/crew ranking.
4. API + case workflow + audit.
5. Operator UI (queue → case detail → map).
6. Scenario replays B and C rehearsed; then A, D, E.
7. Observability, resilience toggles, compose, k6 load test.
8. Docs: data note, responsible-design note, architecture diagram, setup.

## 14. Open decisions

- Stack confirmation (above).
- External LLM allowed? Plan assumes **no** (templates only).
- Load-test concurrency target — PDF says only "modest".
- Submission format/deadline — not in the PDF.
