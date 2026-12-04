# Data note (required: PDF §12.4, §13.6)

All data is **synthetic**. That covers the official Data_Pack (per its README) and everything this project generates. No real customer data or PII is used.

## 1. What was loaded, unchanged

- **Sources.** `Data_Pack/samples/`: dma_master (8), dma_metrics (17), citizen_reports (5), work_orders (4), pressure_events (3), critical_sites (5), crews (5), landmark_gazetteer (8), and dma_boundaries.geojson (2 polygons).
- **Checksums.** The original `Data_Pack.zip` (sha256 `99130d2d…5a9a`) is never modified. The project works on an extracted copy in `data/Data_Pack/`.
- **Rows.** Official rows are stored exactly as validated. Each one carries lineage: source file, row number, `origin=official_sample`.
- **`ground_truth_tag`.** This field is removed from the record and kept in `store.validation_labels`. Only `scripts/validate.py` reads it. Ranking never does (PDF §12 CSV conventions; verified by `tests/test_intel.py::test_ground_truth_never_reaches_ranking` and by the leakage check in `docs/evidence/validation_report.json`).

## 2. Generated history (PDF §12.3: "extend the metrics history … mark generated rows")

| Item | Value |
|---|---|
| Generator | `backend/neurahack/datagen/history.py`, version `history-gen-1.0` |
| Rows | 35 daily rows × 8 DMAs = **280** rows |
| Window | 35 days ending the day before each DMA's **earliest** official observation. Example: DMA-GUL-014 runs 2025-10-24 to 2025-11-27. |
| Seed | `20251201 + CRC32(dma_id)`. The output is byte-for-byte reproducible and a copy is committed as `data/generated/dma_metrics_history_generated.csv`. |
| Method | Anchored on the DMA's earliest official row. `consumption = anchor × (1 + weekday effect + N(0, 1%))`, `inflow = consumption + anchor apparent loss × (1 + N(0, 5%))`, `night_flow = anchor × (1 + N(0, 1.5%))`. |
| Content | "Normal" behaviour only. No leaks, surges or billing artifacts are injected. `data_quality_flags=ok`, no ground-truth tag. |
| Labelling | Lineage `origin=generated`, `generated=true` and the generator version. The UI's DMA metric table shows the origin column. Explanations state "Baseline is 100% generated history (labelled synthetic; see DATA_NOTE)" whenever the baseline window is generated. |
| Validation | Generated rows pass through the same schema and rule validation as official rows. 280 of 280 were accepted. |

### Assumptions [PA]

- The earliest official row of each DMA represents its "normal" state. This holds per the Data_Pack README, where the events start later.
- The weekday effect on consumption is within ±1.2%. This is an engineering assumption, not observed data.
- Noise levels (1%, 5% and 1.5%) are chosen so that a real event of the size seen in the starter data (for example +18% night flow) clearly exceeds the noise.

### Limitations (stated honestly)

- **Circularity.** The baseline is generated from the same starter rows the detector is later tested on. So validation shows the detector separates the injected events from *our* model of normal. It does not show performance on real utility data.
- **Clean history.** The history has no seasonality, holidays, sensor drift or missing days. Real baselines are noisier, so z-score and CUSUM thresholds would need re-tuning.
- **Confidence cap.** Temporal confidence is capped at 0.75 when most of the baseline window is generated.
- **Map coverage.** Map polygons exist for only 2 of 8 DMAs. The other DMAs are drawn at their centroid. Map geography was not extended (optional per PDF §12).

## 3. Scenario replay data

Scenarios A–E are applied from the official files through the same validated ingest path: CLI `neurahack-ingest scenario …` or API `POST /api/scenarios/{id}/apply`.

- **Scenario C.** Each sensor's `status` and `last_live_at` are applied. Metric flag overlays are stored separately. The last known readings keep their original observation timestamps (`values_observed_at`), and the overlay timestamp is recorded as `flags_applied_at`.
- **Scenario E.** `work_order_update.json` is merged by `wo_id` and the owner is preserved. The status change, closure time, resolution code and notes are recorded in the ingest audit. Any linked active case is closed in the case audit trail. `dma_metrics_normalize.csv` is ingested as a new observation.

## 4. Holdout (PDF §12.1, optional)

`holdout_injection.csv` (2 rows) is applied to a **copy** of the store in a documented test (`neurahack-ingest holdout`, `tests/test_ingest.py`, `scripts/validate.py`).

The file has no consumption or inflow values. Those required fields are carried forward from the DMA's last earlier observation, and the row is flagged `estimated`. The supplied fields are listed in lineage.

## 5. Data quirks handled (PDF §12, "Known data quirks")

| Quirk | Handling |
|---|---|
| `data_quality_flags` is a string in CSV but an array in the schema | Split on `\|` before schema validation |
| `duplicate_of` set on only some reports | Explicit link, plus char TF-IDF similarity within 2 h |
| Mixed BN, EN and Banglish; wrong language labels | Script and lexicon detection; mismatches flagged (for example RPT-1010) |
| Overlays with flags but no values (C) | Flags overlaid; last known values kept with their timestamps |
| Literal `null` in work_orders `assignee_role` | Treated as missing |
| Reports without `dma_id_hint` | Mapped through the gazetteer. Ambiguous or unmatched text is flagged for review, not guessed. |
| `billing_batch` makes apparent loss negative | Detected as the artifact signature (rule P3), not a leak |
| `invalid_ingest.csv` | 6 of 6 rows rejected with reason codes and logged; the store is unchanged |
| CSVs without a trailing newline | Reader handles this. Tests that append rows add a separator. |
