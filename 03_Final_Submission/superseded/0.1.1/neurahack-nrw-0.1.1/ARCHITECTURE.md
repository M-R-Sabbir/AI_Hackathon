# Architecture

Water Loss & Leak Prioritization Command Platform (NeuraHack 2026). It runs on CPU only. There is a single Python service, a SQLite case store and an optional Prometheus and Grafana stack.

Labels used in this document:

- **[OR]**: official requirement (cites the PDF section)
- **[ED]**: engineering decision (see `DECISIONS_AND_ASSUMPTIONS.md`)
- **[PA]**: provisional assumption

## 1. Data flow: ingest → roles → fusion → app → monitoring [OR §13.3]

```mermaid
flowchart LR
  subgraph Sources
    S1[Data_Pack/samples<br/>8 CSV + GeoJSON]
    S2[Data_Pack/scenarios A-E<br/>CSV + JSON]
    S3[Generated history<br/>35 d x 8 DMAs, labelled]
    S4[Operator CSV upload]
  end
  subgraph Ingest["Ingest (backend/neurahack/ingest)"]
    V[Schema validation<br/>JSON Schema 2020-12<br/>UTC, rules, refs]
    R[(Rejections + warnings<br/>JSONL + quality report)]
    DS[(In-memory DataStore<br/>+ lineage + validation_labels)]
  end
  subgraph Roles["Intelligence roles (backend/neurahack/intel)"]
    R1[R1 Temporal / NRW anomaly<br/>robust z + CUSUM]
    R2[R2 Hydraulic / stress<br/>pressure events, feed state, WO age]
    R3[R3 Citizen reports NLP<br/>TF-IDF dedup, clusters, gazetteer, BN/EN/Banglish]
    R4[R4 Impact ranker<br/>critical sites, population, loss, SLA]
  end
  F[Fusion policy P1-P6<br/>noisy-OR suspicion, confidence caps,<br/>review_required, no auto-dispatch]
  FB[Fallback ranker<br/>rule-based, all items review_required]
  CA[Crew allocation<br/>capacity + availability]
  EX[Explanations<br/>EN + BN templates bound to evidence]
  subgraph App["FastAPI app (backend/neurahack/api)"]
    Q[/api/queue, /api/queue/:dma/]
    C[(SQLite cases + append-only case_events)]
    UI[Operator UI<br/>queue, map, cases, data, system]
  end
  subgraph Obs["Monitoring"]
    H[/health, /ready/]
    M[/metrics Prometheus/]
    L[JSON logs: stdout + file]
    P[Prometheus] --> G[Grafana dashboard]
  end
  S1 & S2 & S3 & S4 --> V
  V -->|accepted| DS
  V -->|rejected| R
  DS --> R1 & R2 & R3 & R4
  R1 & R2 & R3 & R4 --> F
  F --> CA --> EX --> Q
  F -. fusion unavailable .-> FB --> Q
  Q --> UI
  UI <--> C
  C -- crew load --> CA
  App --> H & M & L
  M --> P
```

Plain-text version of the same flow:

```
 samples/ + scenarios/ + generated history + uploads
        │
        ▼
 INGEST: schema → coerce → UTC → rules → refs → upsert ──► rejections/warnings (logged, never silent)
        │ (lineage: file, row, origin; ground_truth_tag moved to validation_labels)
        ▼
 DataStore ──► R1 temporal ─┐
           ──► R2 hydraulic ├──► FUSION POLICY (P1..P6, caps, review_required) ──► crew allocation ──► explanations
           ──► R3 reports  ─┤          │ fusion down
           ──► R4 impact   ─┘          └──► FALLBACK RANKER (manual review flag)
                                                    │
                                                    ▼
                         FastAPI: /api/queue, cases (SQLite, append-only audit), scenarios, admin toggles
                                                    │
                          Operator UI (static, no CDN) ◄┘   /health /ready /metrics + JSON logs ──► Prometheus ──► Grafana
```

## 2. Components

| Component | Location | Responsibility | Label |
|---|---|---|---|
| Ingest | `backend/neurahack/ingest/` | Loads the 8 baseline files and the GeoJSON. Validates against the official schemas. Rejects invalid rows with reasons and logs them. Replays scenarios A–E. Runs the invalid-ingest test and the holdout test. | [OR §9, §12] |
| History generator | `backend/neurahack/datagen/history.py` | 35 days × 8 DMAs of "normal" history, seeded and labelled `origin=generated` | [OR §12.3] |
| R1 Temporal / NRW anomaly | `intel/temporal.py` | Robust z-score (median/MAD) and CUSUM on night flow and apparent loss, over a 28-day baseline that ends 7 days before the latest observation. Detects night-flow uplift, sustained drift, apparent-loss widening, the billing-artifact signature and demand increase. | [OR §7] |
| R2 Hydraulic / stress | `intel/hydraulic.py` | Pressure-event severity, feed freshness (live, stale or offline), and open work-order age and type | [OR §7] |
| R3 Citizen reports | `intel/reports.py` | Normalises text (Bangla digits). Detects language (BN/EN/Banglish) and flags label mismatches. Classifies complaint type with negation handling. Maps landmarks to DMAs through the gazetteer. Deduplicates on explicit `duplicate_of` or char TF-IDF cosine ≥ 0.75 within 2 h, then clusters with union-find. Flags possible viral repetition. | [OR §7] |
| R4 Impact ranker | `intel/impact.py` | Weighted multi-criteria score: critical sites near the DMA 0.35, population 0.25, excess loss 0.25, SLA urgency 0.15 | [OR §7], weights [ED] |
| Fusion policy | `intel/fusion.py` | Dedicated policy layer. Combines the roles with noisy-OR, applies rules P1–P6, caps confidence, sets `review_required` and the next step, and lists conflicts and alternatives. | [OR §7 "Fusion (mandatory)"] |
| Fallback ranker | `intel/fusion.py::fallback_rank` | Ranks by SLA 40, critical sites 30, raw reports 20 and work-order priority 10. Every item gets `review_required=true`. | [OR §10] |
| Crew allocation | `intel/engine.py::allocate_crews` | Suggests an available crew of the right type that still has capacity. A crew already held by an active case is kept. Suggestions only. | [OR §1 "crew limits"] |
| Explanations | `intel/explain.py` | EN and BN templates that use only stored evidence fields (no LLM) | [OR §8, §15], no-LLM [ED] |
| Engine | `intel/engine.py` | Runs each role inside its own timed `try/except` so a failing role is isolated. Also hosts the role-disable and fusion-unavailable toggles. | [OR §10] |
| API | `api/app.py` | REST, scenario replay, admin toggles, snapshot cache | [ED] FastAPI |
| Cases | `api/cases.py` | State machine (open → assigned → acknowledged → in_progress → resolved → closed, plus escalate, reopen and note). Append-only `case_events` table, CSV audit export. Scenario E closes the linked case. | [OR §4, §6, §9 E] |
| Observability | `api/obs.py`, `deploy/` | Prometheus metrics `nh_*`, JSON logs, Grafana dashboard | [OR §11] |
| UI | `backend/neurahack/static/` | Vanilla JS with an SVG map and no external CDN. Tabs: queue and detail, map, cases, data and scenarios, system and resilience. | [OR §6, §13.5] |

## 3. Ranking maths [ED]

- Role evidence is `E_k = score_k × confidence_k`.
- Suspicion is `1 − (1 − 0.9·E_temporal)(1 − 0.6·E_hydraulic)(1 − 0.5·E_reports)` (noisy-OR).
- Priority is `100 × suspicion × (0.5 + 0.5 × impact)`.
- Overall confidence is the contribution-weighted mean of the role confidences, adjusted by the policy rules below.
- Caps are applied **last**, and the global cap is 0.85.
- Bands: high ≥ 0.70, medium ≥ 0.45, otherwise low.
- `review_required` is true when the band is not high or a rule flagged the item. Exception: "monitor" items are flagged only when a rule fired.

| Rule | Trigger | Effect |
|---|---|---|
| P1 role_gap | A role is disabled or errored | Fuse the remaining roles, confidence × 0.85, gap listed, review required |
| P2 degraded_feed | Pressure feed stale or offline, or metric flags stale or estimated | Cap 0.45 (stale) or 0.35 (offline). Rank basis frozen at the last live time. Last-known values shown with their timestamps. |
| P3 billing_artifact | `billing_batch` flag, or consumption up while inflow is flat (negative apparent loss) | Physical-loss hypothesis not supported; next step is meter review |
| P4 reports_vs_scada | Report cluster, but night flow is flat and there is no pressure event | Verification first, hydraulic confidence × 0.5, cap 0.5 |
| P5 multi_cause | Night-flow uplift together with a consumption increase | Multi-cause narrative (leak plus demand), review required |
| P6 corroborated | Physical pattern agrees with reports or pressure | +0.1, still capped |

## 4. Runtime and state [ED]

- There is one uvicorn worker, because scenario replay state (DataStore and overlays) lives in memory. Cases persist in SQLite in WAL mode, on a Docker volume.
- The queue snapshot is cached. The cache key is (state version, disabled roles, fusion flag, DB health), and every state change bumps the version.
- If the case DB is unavailable, the queue and evidence are still served from memory. Case endpoints return 503 with a read-only message.
- After a restart, scenario overlays reset to baseline, which is reproducible because they are replayed from the official files. Cases survive.

## 5. Security and hygiene [OR §11 Hygiene]

- There are no hard-coded secrets. Admin and demo actions need the `X-Admin-Token` header, compared with `hmac.compare_digest`, against `NEURAHACK_ADMIN_TOKEN` from `.env`. If that variable is unset, admin actions are disabled (503).
- Pydantic validates inputs (case actions, DMA ID pattern, actor length) and the official JSON schemas validate uploads.
- Logs redact report text and lat/lon. Request logs never include request bodies.
- The container runs as a non-root user (uid 10001). Ports bind to 127.0.0.1 by default.
