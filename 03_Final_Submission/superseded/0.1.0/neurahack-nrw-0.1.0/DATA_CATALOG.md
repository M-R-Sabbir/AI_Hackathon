# Data catalog

**Source.** Official `00_Original_Materials/Data_Pack.zip` (sha256 `99130d2d3519fb9639084c9ba8d3fd4ea1bdf6a6272268bff91acb3becb75a9a`, 29 files). Extracted unchanged to `data/Data_Pack/`.

**Row counts.** These are data rows (excluding the header) as counted by the ingest run (`data/processed/*/quality_report.md`).

## Baseline files (`samples/`)

| File | Schema | Rows | Key | Notes and quirks |
|---|---|---:|---|---|
| dma_master.csv | dma_master.schema.json | 8 | dma_id | `parent_dma_id` empty in all 8 rows; centroid lat/lon; population_est |
| dma_metrics.csv | dma_metrics.schema.json | 17 | (dma_id, ts) | 4 days for 3 DMAs, 1 day for the rest. `data_quality_flags` is a string in CSV and an array in the schema. 5 rows carry `ground_truth_tag` (3 physical_leak_onset, 1 billing_batch_artifact, 1 heat_demand_surge). |
| citizen_reports.csv | citizen_reports.schema.json | 5 | report_id | `duplicate_of` set on 1 row; 1 row has no lat/lon; RPT-1010 is Banglish labelled `en` |
| work_orders.csv | work_orders.schema.json | 4 | wo_id | `assignee_role` is the literal `null` in 2 rows |
| pressure_events.csv | pressure_events.schema.json | 3 | event_id | 1 open event (`ts_end` empty) |
| critical_sites.csv | critical_sites.schema.json | 5 | site_id | 2 clinics, 2 schools, 1 hospital, with lat/lon |
| crews.csv | crews.schema.json | 5 | crew_id | Only CREW-N1 (night acoustic) is available on the evening of 2025-12-01; CREW-N2 is busy |
| landmark_gazetteer.csv | landmark_gazetteer.schema.json | 8 | landmark_id | Pipe-separated aliases (BN, EN, Banglish); not complete |
| dma_boundaries.geojson | (GeoJSON checks) | 2 features | dma_id | Polygons for 2 of 8 DMAs |
| invalid_ingest.csv | dma_metrics | 6 | | Must all be rejected. Observed reasons: schema_minimum, schema_format, unknown_dma_id, schema_enum, schema_type, schema_required. |
| holdout_injection.csv | (partial dma_metrics) | 2 | | dma_id, ts, night_flow_kl_h, tag, note. Applied to a copy only. |

## Scenario files (`scenarios/`)

| ID | File | Rows | Applied as |
|---|---|---:|---|
| A | scenario_a_billing_spike/dma_metrics_overlay.csv | 1 | New dma_metrics observation (DMA-JTR-002, billing_batch, tagged billing_batch_artifact) |
| B | scenario_b_report_flood/citizen_reports_burst.csv | 10 | New citizen reports. 3 have no hint and are mapped by the gazetteer. Duplicates are clustered. |
| B | scenario_b_report_flood/dma_metrics_overlay.csv | 1 | Flat metrics at 18:00Z for DMA-DHN-003 |
| C | scenario_c_stale_pressure/pressure_feed_status.json | 3 sensors | `sensor_feed_status` table, plus metric flag overlays that keep the last known values |
| D | scenario_d_combined_stress/dma_metrics_overlay.csv | 2 | MDP-007 tagged physical_leak_onset then heat_demand_surge |
| E | scenario_e_case_closure/work_order_update.json | 1 | Merge into WO-8831 by wo_id (owner preserved); audit entry; linked case closed |
| E | scenario_e_case_closure/dma_metrics_normalize.csv | 1 | New observation for GUL-014 (night flow back to normal) |

## Schemas (`schemas/`)

There are 10 JSON Schema files (draft 2020-12): dma_master, dma_metrics, citizen_reports, work_orders, pressure_events, critical_sites, crews, landmark_gazetteer, pressure_feed_status and work_order_update. They are used as is for validation. A custom format checker enforces strict UTC `date-time`.

## Project-generated data

| Item | Location | Rows | Label |
|---|---|---:|---|
| Generated metric history | Generated in memory at load; a copy is in `data/generated/dma_metrics_history_generated.csv` | 280 | `origin=generated`, `generator=history-gen-1.0`, seed 20251201 (see `docs/DATA_NOTE.md`) |
| Ingest outputs | `data/processed/<run>/` (gitignored; regenerate with `neurahack-ingest all`) | | quality_report.{json,md}, rejections.jsonl, warnings.jsonl, manifest.json, tables, state |
| Case database | `var/cases.sqlite3` locally, or Docker volume `case-db` (gitignored) | | Synthetic operator actions only |

## Derived tables (in memory)

| Table | Origin | Purpose |
|---|---|---|
| sensor_feed_status | Scenario C | Per-sensor live, stale or offline status and `last_live_at` |
| metric_flag_overlays | Scenario C | Flags applied at a time, separate from the observed values |
| work_order_audit | Scenario E | Change log: status, closure, resolution, notes, preserved owner |
| validation_labels | All `ground_truth_tag` values | Offline validation only |
| lineage | Every row | Source file, row, origin, ingest version |
