"""Registry of every Data_Pack input: which schema validates it and how it is keyed.

File lists mirror PDF section 12 ("Your responsibilities") and section 9 (scenario table).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceSpec:
    table: str
    schema_file: str
    key: tuple[str, ...]
    # dma_id fields that must exist in dma_master, otherwise the row is rejected.
    dma_ref_fields: tuple[str, ...] = ()
    # Hint fields: an unknown value is cleared (kept in the warning) instead of rejecting the row.
    dma_hint_fields: tuple[str, ...] = ()
    # CSV string -> array fields ("stale|estimated"), per the schema description.
    pipe_array_fields: tuple[str, ...] = ()
    # Redacted in logs and rejection files (PDF section 11, "redact PII in logs").
    pii_fields: tuple[str, ...] = ()
    # Moved out of the record into validation_labels so ranking can never read them (PDF section 12).
    validation_only_fields: tuple[str, ...] = ()
    # Fields profiled (value counts) in the quality report.
    profile_fields: tuple[str, ...] = ()


SPECS: dict[str, SourceSpec] = {
    "dma_master": SourceSpec("dma_master", "dma_master.schema.json", ("dma_id",)),
    "dma_metrics": SourceSpec(
        "dma_metrics",
        "dma_metrics.schema.json",
        ("dma_id", "ts"),
        dma_ref_fields=("dma_id",),
        pipe_array_fields=("data_quality_flags",),
        validation_only_fields=("ground_truth_tag",),
        profile_fields=("data_quality_flags",),
    ),
    "citizen_reports": SourceSpec(
        "citizen_reports",
        "citizen_reports.schema.json",
        ("report_id",),
        dma_hint_fields=("dma_id_hint",),
        pii_fields=("text", "lat", "lon"),
        profile_fields=("channel", "language"),
    ),
    "work_orders": SourceSpec(
        "work_orders",
        "work_orders.schema.json",
        ("wo_id",),
        dma_ref_fields=("dma_id",),
        profile_fields=("status", "type", "priority_hint"),
    ),
    "pressure_events": SourceSpec(
        "pressure_events",
        "pressure_events.schema.json",
        ("event_id",),
        dma_ref_fields=("dma_id",),
        profile_fields=("severity", "feed_status"),
    ),
    "critical_sites": SourceSpec(
        "critical_sites",
        "critical_sites.schema.json",
        ("site_id",),
        dma_ref_fields=("dma_id",),
        profile_fields=("site_type",),
    ),
    "crews": SourceSpec(
        "crews", "crews.schema.json", ("crew_id",), profile_fields=("status", "shift", "crew_type")
    ),
    "landmark_gazetteer": SourceSpec(
        "landmark_gazetteer", "landmark_gazetteer.schema.json", ("landmark_id",), dma_ref_fields=("dma_id",)
    ),
}

# Load order matters: dma_master first so every other file can be checked against it.
BASELINE_FILES: tuple[tuple[str, str], ...] = (
    ("dma_master", "samples/dma_master.csv"),
    ("dma_metrics", "samples/dma_metrics.csv"),
    ("citizen_reports", "samples/citizen_reports.csv"),
    ("work_orders", "samples/work_orders.csv"),
    ("pressure_events", "samples/pressure_events.csv"),
    ("critical_sites", "samples/critical_sites.csv"),
    ("crews", "samples/crews.csv"),
    ("landmark_gazetteer", "samples/landmark_gazetteer.csv"),
)
BOUNDARIES_FILE = "samples/dma_boundaries.geojson"
INVALID_TEST_FILE = ("dma_metrics", "samples/invalid_ingest.csv")
HOLDOUT_FILE = "samples/holdout_injection.csv"

# kind: "csv" (validated with SPECS[table]), "pressure_feed_status" or "work_order_update".
SCENARIOS: dict[str, tuple[tuple[str, str | None, str], ...]] = {
    "A": (("csv", "dma_metrics", "scenarios/scenario_a_billing_spike/dma_metrics_overlay.csv"),),
    "B": (
        ("csv", "citizen_reports", "scenarios/scenario_b_report_flood/citizen_reports_burst.csv"),
        ("csv", "dma_metrics", "scenarios/scenario_b_report_flood/dma_metrics_overlay.csv"),
    ),
    "C": (("pressure_feed_status", None, "scenarios/scenario_c_stale_pressure/pressure_feed_status.json"),),
    "D": (("csv", "dma_metrics", "scenarios/scenario_d_combined_stress/dma_metrics_overlay.csv"),),
    "E": (
        ("work_order_update", None, "scenarios/scenario_e_case_closure/work_order_update.json"),
        ("csv", "dma_metrics", "scenarios/scenario_e_case_closure/dma_metrics_normalize.csv"),
    ),
}

SCENARIO_DESCRIPTIONS = {
    "A": "Billing-cycle consumption spike",
    "B": "Many duplicate reports, stable DMA metrics",
    "C": "Stale / delayed pressure ingest",
    "D": "Heat demand + real leak in one DMA",
    "E": "Work order closed; metrics normalize",
}
