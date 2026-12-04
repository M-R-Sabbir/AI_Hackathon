"""Ingestion layer tests against the real Data_Pack plus deliberately corrupted copies."""
import json
from datetime import datetime, timezone

from neurahack.ingest import load_baseline, load_holdout, replay_scenarios, run_invalid_ingest_test
from neurahack.ingest.logs import JsonFormatter
from neurahack.ingest.report import write_run_outputs

OFFICIAL_ROWS = {
    "dma_master": 8, "dma_metrics": 17, "citizen_reports": 5, "work_orders": 4,
    "pressure_events": 3, "critical_sites": 5, "crews": 5, "landmark_gazetteer": 8,
}


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def by_file(run, file):
    return next(s for s in run.sources if s.file == file)


# -- baseline -----------------------------------------------------------------------------------
def test_baseline_loads_every_official_row(baseline):
    store, run = baseline
    for table, n in OFFICIAL_ROWS.items():
        rep = by_file(run, f"samples/{table}.csv")
        assert (rep.rows_read, rep.accepted, rep.rejected) == (n, n, 0), table
    assert len(store.table("dma_boundaries")) == 2
    assert run.status == "ok"
    assert all(s.accounted for s in run.sources)


def test_original_rows_unchanged_and_generated_rows_labelled(baseline, data_dir):
    store, _ = baseline
    lineage = store.lineage["dma_metrics"]
    official = {k: v for k, v in lineage.items() if v["origin"] == "official_sample"}
    generated = {k: v for k, v in lineage.items() if v["origin"] == "generated"}
    assert len(official) == 17 and len(generated) == 8 * 35
    assert all(v["generated"] is True for v in generated.values())
    # official values match the CSV exactly
    gul = store.get("dma_metrics", ("DMA-GUL-014", utc(2025, 12, 1)))
    assert (gul["metered_consumption_kl"], gul["night_flow_kl_h"], gul["inflow_kl"]) == (706.0, 21.5, 778.0)
    # generated rows never overlap or precede-replace official rows
    for dma in store.dma_ids():
        first_official = min(ts for (d, ts), v in official.items() if d == dma)
        assert all(ts < first_official for (d, ts) in generated if d == dma)


def test_ground_truth_is_split_out_of_records(baseline):
    store, _ = baseline
    assert all("ground_truth_tag" not in r for r in store.table("dma_metrics").values())
    labels = {(lbl["key"][0], lbl["value"]) for lbl in store.validation_labels}
    assert ("DMA-DHN-003", "billing_batch_artifact") in labels


def test_quirks_normalised(baseline):
    store, _ = baseline
    assert store.get("work_orders", ("WO-9100",))["assignee_role"] is None  # literal "null"
    assert store.get("dma_metrics", ("DMA-DHN-003", utc(2025, 11, 30)))["data_quality_flags"] == ["billing_batch"]
    rpt = store.get("citizen_reports", ("RPT-1003",))
    assert rpt["lat"] is None and rpt["duplicate_of"] == "RPT-1001"


# -- invalid ingest -----------------------------------------------------------------------------
def test_invalid_ingest_rejects_all_rows_with_expected_reasons(baseline, data_dir):
    store, run = run_invalid_ingest_test(data_dir, baseline[0])
    check = run.checks["invalid_ingest_test"]
    assert check["passed"] and check["rows_rejected"] == 6 and check["store_unchanged"]
    codes = {r["row"]: r["codes"] for r in check["rejections"]}
    assert codes == {
        2: ["schema_minimum"],          # negative consumption
        3: ["schema_format"],           # not-a-timestamp
        4: ["unknown_dma_id"],          # DMA-XXX-999 not in master
        5: ["schema_enum"],             # unknown_flag
        6: ["schema_type"],             # "abc"
        7: ["schema_required"],         # empty dma_id
    }


# -- failure handling on corrupted copies -------------------------------------------------------
def test_missing_file_is_reported_not_fatal(pack_copy):
    (pack_copy / "samples" / "crews.csv").unlink()
    store, run = load_baseline(pack_copy)
    rep = by_file(run, "samples/crews.csv")
    assert rep.file_errors[0]["code"] == "file_missing"
    assert run.status == "partial"
    assert len(store.table("work_orders")) == 4  # other files still loaded


def test_bad_encoding_and_missing_column(pack_copy):
    (pack_copy / "samples" / "pressure_events.csv").write_bytes(b"event_id,dma_id\n\xff\xfe,bad\n")
    path = pack_copy / "samples" / "critical_sites.csv"
    path.write_text("site_id,name,site_type,dma_id,lat\nSITE-1,X,clinic,DMA-GUL-014,23.7\n", encoding="utf-8")
    _, run = load_baseline(pack_copy)
    assert by_file(run, "samples/pressure_events.csv").file_errors[0]["code"] == "file_encoding_error"
    rep = by_file(run, "samples/critical_sites.csv")
    assert rep.file_errors[0]["code"] == "missing_required_columns" and rep.rejected == 1


def test_duplicates_identical_vs_conflicting(pack_copy):
    path = pack_copy / "samples" / "work_orders.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines.append(lines[1])  # exact duplicate of WO-8831
    lines.append(lines[2].replace("72", "10"))  # WO-9012 with different SLA -> conflict
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _, run = load_baseline(pack_copy)
    rep = by_file(run, "samples/work_orders.csv")
    assert (rep.accepted, rep.duplicates_identical, rep.rejected) == (4, 1, 1)
    assert rep.reject_reasons["duplicate_key_conflict"] == 1
    assert rep.accounted


def append_lines(path, *lines):
    text = path.read_text(encoding="utf-8")
    sep = "" if text.endswith("\n") else "\n"  # several official CSVs have no trailing newline
    path.write_text(text + sep + "".join(lines), encoding="utf-8")


def test_malformed_rows_and_non_utc(pack_copy):
    path = pack_copy / "samples" / "citizen_reports.csv"
    append_lines(
        path,
        "RPT-9001,2025-12-01T16:00:00+06:00,app,hello,en,,,,,\n",  # non-UTC offset
        "RPT-9002,2025-12-01T16:00:00Z,app,too,many,fields,,,,,,extra\n",
        "RPT-9003,2025-12-01T16:00:00Z,app,unknown hint,en,,DMA-ZZZ-000,23.7,,\n",
    )
    store, run = load_baseline(pack_copy)
    rep = by_file(run, "samples/citizen_reports.csv")
    assert rep.reject_reasons["timestamp_not_utc"] == 1
    assert rep.reject_reasons["malformed_row_extra_fields"] == 1
    kept = store.get("citizen_reports", ("RPT-9003",))
    assert kept["dma_id_hint"] is None and kept["lat"] is None  # cleared, with warnings
    assert rep.warning_reasons["unknown_dma_hint_cleared"] == 1
    assert rep.warning_reasons["partial_coordinates_cleared"] == 1


def test_rejection_logs_redact_report_text(pack_copy, tmp_path):
    append_lines(pack_copy / "samples" / "citizen_reports.csv",
                 "RPT-9100,bad-ts,app,my private complaint text,en,,,23.75,90.36,\n")
    store, run = load_baseline(pack_copy)
    write_run_outputs(tmp_path / "out", run, store)
    text = (tmp_path / "out" / "rejections.jsonl").read_text(encoding="utf-8")
    assert "my private complaint text" not in text and "23.75" not in text
    assert "<redacted:" in text


def test_json_formatter_scrubs_pii_keys():
    import logging

    rec = logging.LogRecord("x", logging.INFO, "", 0, "evt", None, None)
    rec.fields = {"raw": {"text": "secret", "lat": 23.7, "report_id": "R1"}}
    out = json.loads(JsonFormatter().format(rec))
    assert out["raw"] == {"text": "<redacted>", "lat": "<redacted>", "report_id": "R1"}


# -- scenarios ----------------------------------------------------------------------------------
def test_scenario_c_keeps_last_readings_and_original_timestamps(baseline, data_dir):
    store, run = replay_scenarios(data_dir, ["C"], baseline[0])
    assert run.status == "ok"
    assert store.ingest_status["global_ingest_status"] == "degraded"
    status = {k[0]: v["feed_status"] for k, v in store.table("sensor_feed_status").items()}
    assert status == {"SNS-GUL-14A": "stale", "SNS-MDP-07B": "offline", "SNS-DHN-03": "live"}
    eff = store.effective_metric_state("DMA-GUL-014")
    assert eff["values_observed_at"] == utc(2025, 12, 1) and eff["night_flow_kl_h"] == 21.5
    assert eff["flags_applied_at"] == utc(2025, 12, 1, 18) and set(eff["data_quality_flags"]) == {"stale", "estimated"}
    # no fabricated metric row at the overlay time
    assert ("DMA-GUL-014", utc(2025, 12, 1, 18)) not in store.table("dma_metrics")


def test_scenario_e_merges_work_order_and_audits(baseline, data_dir):
    store, _ = replay_scenarios(data_dir, ["E"], baseline[0])
    wo = store.get("work_orders", ("WO-8831",))
    assert wo["status"] == "closed" and wo["resolution_code"] == "leak_repaired"
    assert wo["assignee_role"] == "crew_lead_night"  # owner preserved
    audit = store.work_order_audit[0]
    assert audit["changes"]["status"] == {"from": "open", "to": "closed"}
    assert ("DMA-GUL-014", utc(2025, 12, 2)) in store.table("dma_metrics")


def test_scenario_b_reports_and_bc_together(baseline, data_dir):
    store, run = replay_scenarios(data_dir, ["B", "C"], baseline[0])
    assert run.status == "ok"
    burst = [r for r in store.table("citizen_reports").values() if r["report_id"].startswith("RPT-B-")]
    assert len(burst) == 10
    assert sum(1 for r in burst if r["dma_id_hint"] is None) == 3


def test_scenarios_are_idempotent(baseline, data_dir):
    store, _ = replay_scenarios(data_dir, ["A", "B", "C", "D", "E"], baseline[0])
    again, run = replay_scenarios(data_dir, ["A", "B", "C", "D", "E"], store)
    assert again.digest() == store.digest()
    assert sum(s.rejected for s in run.sources) == 0


def test_baseline_is_reproducible(data_dir, baseline):
    store2, _ = load_baseline(data_dir)
    assert store2.digest() == baseline[0].digest()


def test_holdout_runs_on_a_copy(baseline, data_dir):
    store, run = load_holdout(data_dir, baseline[0])
    row = store.get("dma_metrics", ("DMA-BRD-005", utc(2025, 12, 2)))
    assert row["night_flow_kl_h"] == 14.2 and row["data_quality_flags"] == ["estimated"]
    assert ("DMA-BRD-005", utc(2025, 12, 2)) not in baseline[0].table("dma_metrics")
