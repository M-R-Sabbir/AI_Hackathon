"""Per-run accounting: every input row ends up accepted, rejected or a counted duplicate.

Outputs written for each run (see write_run_outputs):
  quality_report.json / quality_report.md  counts, reasons, missing values, coverage
  rejections.jsonl                         one line per rejected row/feature/file (PII redacted)
  warnings.jsonl                           accepted rows that carry a warning
  manifest.json                            input/schema hashes, versions, output hashes
  tables/*.json, state/*.json              the ingested data itself
"""
from __future__ import annotations

import hashlib
import json
import logging
import platform
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import INGEST_VERSION
from .issues import Issue
from .logs import REDACTED, log_event
from .store import DataStore, jsonable


def redact_row(raw: dict, pii_fields: tuple[str, ...]) -> dict:
    out = {}
    for k, v in raw.items():
        if k in pii_fields and v not in (None, ""):
            out[k] = f"<redacted:{len(str(v))} chars>" if k == "text" else REDACTED
        else:
            out[k] = v
    return out


@dataclass
class SourceReport:
    file: str
    table: str
    origin: str
    rows_read: int = 0
    accepted: int = 0
    updated: int = 0
    rejected: int = 0
    duplicates_identical: int = 0
    warned_rows: set = field(default_factory=set)
    reject_reasons: Counter = field(default_factory=Counter)
    warning_reasons: Counter = field(default_factory=Counter)
    missing_values: Counter = field(default_factory=Counter)
    normalizations: Counter = field(default_factory=Counter)
    value_counts: dict = field(default_factory=dict)
    ts_range: dict = field(default_factory=dict)
    unknown_columns: list = field(default_factory=list)
    file_errors: list = field(default_factory=list)

    @property
    def rows_with_warnings(self) -> int:
        return len(self.warned_rows)

    @property
    def accounted(self) -> bool:
        return self.rows_read == self.accepted + self.updated + self.rejected + self.duplicates_identical

    @property
    def status(self) -> str:
        if self.file_errors:
            return "file_rejected"
        if self.rejected:
            return "completed_with_rejections"
        return "ok"

    def note_timestamp(self, fld: str, dt: datetime) -> None:
        lo, hi = self.ts_range.get(fld, (dt, dt))
        self.ts_range[fld] = (min(lo, dt), max(hi, dt))

    def note_values(self, fld: str, value: object) -> None:
        c = self.value_counts.setdefault(fld, Counter())
        for v in value if isinstance(value, list) else [value]:
            c[str(v)] += 1

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "table": self.table,
            "origin": self.origin,
            "status": self.status,
            "rows_read": self.rows_read,
            "accepted": self.accepted,
            "updated": self.updated,
            "rejected": self.rejected,
            "duplicates_identical": self.duplicates_identical,
            "rows_with_warnings": self.rows_with_warnings,
            "all_rows_accounted_for": self.accounted,
            "reject_reasons": dict(sorted(self.reject_reasons.items())),
            "warning_reasons": dict(sorted(self.warning_reasons.items())),
            "missing_values": dict(sorted(self.missing_values.items())),
            "normalizations": dict(sorted(self.normalizations.items())),
            "value_counts": {k: dict(sorted(v.items())) for k, v in sorted(self.value_counts.items())},
            "timestamp_range": {k: [jsonable(lo), jsonable(hi)] for k, (lo, hi) in sorted(self.ts_range.items())},
            "unknown_columns_ignored": self.unknown_columns,
            "file_errors": self.file_errors,
        }


class RunReport:
    def __init__(self, name: str, data_dir: Path):
        self.name = name
        self.data_dir = data_dir
        self.started_at = datetime.now(timezone.utc)
        self.finished_at: datetime | None = None
        self.sources: list[SourceReport] = []
        self.rejections: list[dict] = []
        self.warnings: list[dict] = []
        self.events: list[dict] = []
        self.checks: dict = {}
        self.inputs: dict[str, str] = {}

    # -- recording ----------------------------------------------------------------------------
    def source(self, file: str, table: str, origin: str) -> SourceReport:
        rep = SourceReport(file, table, origin)
        self.sources.append(rep)
        return rep

    def add_input(self, rel: str) -> None:
        path = self.data_dir / rel
        if path.is_file():
            self.inputs[rel] = hashlib.sha256(path.read_bytes()).hexdigest()

    def reject(self, rep: SourceReport, row: object, issues: list[Issue], raw: dict | None, key: object = None) -> None:
        errors = [i for i in issues if i.is_error]
        rep.rejected += 1
        for i in errors:
            rep.reject_reasons[i.code] += 1
        entry = {
            "file": rep.file,
            "table": rep.table,
            "origin": rep.origin,
            "row": row,
            "key": jsonable(key),
            "errors": [i.to_dict() for i in errors],
            "raw": raw,
        }
        self.rejections.append(entry)
        log_event("record_rejected", logging.WARNING, **entry)

    def warn(self, rep: SourceReport, row: object, issues: list[Issue], key: object = None) -> None:
        warns = [i for i in issues if not i.is_error]
        if not warns:
            return
        rep.warned_rows.add(str(row))
        for i in warns:
            rep.warning_reasons[i.code] += 1
        entry = {"file": rep.file, "table": rep.table, "row": row, "key": jsonable(key),
                 "warnings": [i.to_dict() for i in warns]}
        self.warnings.append(entry)
        log_event("record_warning", logging.INFO, **entry)

    def file_error(self, rep: SourceReport, code: str, message: str, rows_affected: int = 0) -> None:
        rep.file_errors.append({"code": code, "message": message})
        rep.rejected += rows_affected
        rep.rows_read = max(rep.rows_read, rep.rejected)
        rep.reject_reasons[code] += rows_affected or 1
        entry = {"file": rep.file, "table": rep.table, "origin": rep.origin, "row": None,
                 "errors": [{"code": code, "message": message, "source": "structure", "severity": "error",
                             "field": None}],
                 "rows_affected": rows_affected}
        self.rejections.append(entry)
        log_event("file_rejected", logging.ERROR, **entry)

    def event(self, name: str, **fields: object) -> None:
        entry = {"event": name, **jsonable(fields)}
        self.events.append(entry)
        log_event(name, logging.INFO, **fields)

    # -- summary ------------------------------------------------------------------------------
    @property
    def status(self) -> str:
        if any(s.file_errors for s in self.sources):
            return "partial"
        if any(s.rejected for s in self.sources):
            return "completed_with_rejections"
        return "ok"

    def to_dict(self) -> dict:
        totals = Counter()
        for s in self.sources:
            for k in ("rows_read", "accepted", "updated", "rejected", "duplicates_identical", "rows_with_warnings"):
                totals[k] += getattr(s, k)
        return {
            "run": self.name,
            "status": self.status,
            "ingest_version": INGEST_VERSION,
            "totals": dict(totals),
            "all_rows_accounted_for": all(s.accounted for s in self.sources),
            "sources": [s.to_dict() for s in self.sources],
            "checks": jsonable(self.checks),
            "events": self.events,
        }


def coverage(store: DataStore) -> dict:
    """Facts about what the data covers - feeds the data note and flags what later layers must handle."""
    dmas = sorted(store.dma_ids())
    metrics: dict[str, list] = {d: [] for d in dmas}
    origins: dict[str, Counter] = {d: Counter() for d in dmas}
    lineage = store.lineage.get("dma_metrics", {})
    for (d, ts) in store.table("dma_metrics"):
        metrics.setdefault(d, []).append(ts)
        origins.setdefault(d, Counter())[lineage.get((d, ts), {}).get("origin", "unknown")] += 1
    per_dma = {
        d: {"observations": len(v), "by_origin": dict(sorted(origins[d].items())),
            "first_ts": jsonable(min(v)) if v else None, "last_ts": jsonable(max(v)) if v else None}
        for d, v in sorted(metrics.items())
    }
    reports = store.table("citizen_reports").values()
    crew_roles = {c.get("assignee_role") for c in store.table("crews").values()}
    return {
        "metric_observations_per_dma": per_dma,
        "dmas_without_metrics": [d for d, v in per_dma.items() if v["observations"] == 0],
        "dmas_without_boundary_polygon": [d for d in dmas if (d,) not in store.table("dma_boundaries")],
        "reports_without_dma_hint": sorted(r["report_id"] for r in reports if not r.get("dma_id_hint")),
        "reports_without_coordinates": sorted(r["report_id"] for r in reports if r.get("lat") is None),
        "reports_marked_duplicate_of": sorted(r["report_id"] for r in reports if r.get("duplicate_of")),
        "work_order_roles_without_crew": sorted(
            {w["assignee_role"] for w in store.table("work_orders").values()
             if w.get("assignee_role") and w["assignee_role"] not in crew_roles}
        ),
    }


def _markdown(report: dict, manifest: dict) -> str:
    lines = [
        f"# Ingestion quality report: `{report['run']}`",
        "",
        f"- Status: **{report['status']}**",
        f"- Ingest version: `{report['ingest_version']}`",
        f"- All rows accounted for (read = accepted + updated + rejected + duplicates): "
        f"**{report['all_rows_accounted_for']}**",
        f"- Store digest: `{manifest['store_digest']}`",
        "",
        "| File | Table | Read | Accepted | Updated | Rejected | Duplicates | Warnings | Status |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for s in report["sources"]:
        lines.append(
            f"| `{s['file']}` | {s['table']} | {s['rows_read']} | {s['accepted']} | {s['updated']} | "
            f"{s['rejected']} | {s['duplicates_identical']} | {s['rows_with_warnings']} | {s['status']} |"
        )
    lines += ["", "## Rejection reasons", ""]
    any_rej = False
    for s in report["sources"]:
        for code, n in s["reject_reasons"].items():
            lines.append(f"- `{s['file']}`: `{code}` x{n}")
            any_rej = True
    if not any_rej:
        lines.append("- none")
    lines += ["", "## Warnings (rows kept)", ""]
    any_w = False
    for s in report["sources"]:
        for code, n in s["warning_reasons"].items():
            lines.append(f"- `{s['file']}`: `{code}` x{n}")
            any_w = True
    if not any_w:
        lines.append("- none")
    lines += ["", "## Missing values (empty or literal `null`)", ""]
    any_m = False
    for s in report["sources"]:
        if s["missing_values"]:
            any_m = True
            vals = ", ".join(f"`{k}` {v}" for k, v in s["missing_values"].items())
            lines.append(f"- `{s['file']}`: {vals}")
    if not any_m:
        lines.append("- none")
    if report["events"]:
        lines += ["", "## Scenario / state events", ""]
        for e in report["events"]:
            detail = {k: v for k, v in e.items() if k != "event"}
            lines.append(f"- **{e['event']}**: `{json.dumps(detail, ensure_ascii=False)}`")
    if report["checks"]:
        lines += ["", "## Checks", "", "```json", json.dumps(report["checks"], indent=2, ensure_ascii=False), "```"]
    return "\n".join(lines) + "\n"


def write_run_outputs(out_dir: Path, run: RunReport, store: DataStore) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    run.finished_at = datetime.now(timezone.utc)
    output_digests = store.export(out_dir)
    report = run.to_dict()

    def dump_jsonl(path: Path, rows: list[dict]) -> None:
        path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows),
                        encoding="utf-8")

    dump_jsonl(out_dir / "rejections.jsonl", run.rejections)
    dump_jsonl(out_dir / "warnings.jsonl", run.warnings)
    manifest = {
        "run": run.name,
        "status": run.status,
        "ingest_version": INGEST_VERSION,
        "python": platform.python_version(),
        "started_at": jsonable(run.started_at),
        "finished_at": jsonable(run.finished_at),
        "data_dir": str(run.data_dir),
        "input_sha256": dict(sorted(run.inputs.items())),
        "output_sha256": dict(sorted(output_digests.items())),
        "store_digest": store.digest(),
    }
    (out_dir / "quality_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    (out_dir / "quality_report.md").write_text(_markdown(report, manifest), encoding="utf-8")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    log_event("run_outputs_written", out_dir=str(out_dir), status=run.status, store_digest=manifest["store_digest"])
    return manifest
