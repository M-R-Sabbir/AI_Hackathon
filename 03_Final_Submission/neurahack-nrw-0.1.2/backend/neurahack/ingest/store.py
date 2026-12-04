"""In-memory store for ingested data, with key-based duplicate detection and deterministic export.

This is the hand-off point to the next layer (database / intelligence roles). It keeps:
  tables                 validated records keyed by each source's natural key
  lineage                where every record came from (file, row, origin)
  validation_labels      ground_truth_tag values, split out so ranking can never read them
  metric_flag_overlays   Scenario C flag-only overlays (values retained from the last observation)
  sensor_feed_status     current per-sensor feed status (Scenario C)
  ingest_status          global ingest status (Scenario C)
  work_order_audit       append-only history of work-order changes (Scenario E)
"""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime
from pathlib import Path

from .timeutil import fmt_ts

INSERTED, UPDATED, DUPLICATE, CONFLICT = "inserted", "updated", "duplicate_identical", "conflict"


def jsonable(v: object) -> object:
    if isinstance(v, datetime):
        return fmt_ts(v)
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return v


def _sort_key(key: tuple) -> tuple:
    return tuple(str(jsonable(k)) for k in key)


class DataStore:
    def __init__(self) -> None:
        self.tables: dict[str, dict[tuple, dict]] = {}
        self.lineage: dict[str, dict[tuple, dict]] = {}
        self.validation_labels: list[dict] = []
        self.ingest_status: dict = {"global_ingest_status": "ok", "source": "default"}
        self.work_order_audit: list[dict] = []

    # -- writes -------------------------------------------------------------------------------
    def upsert(self, table: str, key: tuple, record: dict, lineage: dict, replace: bool = False) -> str:
        rows = self.tables.setdefault(table, {})
        lin = self.lineage.setdefault(table, {})
        existing = rows.get(key)
        if existing is None:
            rows[key] = record
            lin[key] = lineage
            return INSERTED
        if existing == record:
            return DUPLICATE
        if replace:
            rows[key] = record
            history = lin.get(key, {}).get("superseded", []) + [lin.get(key, {})]
            lin[key] = {**lineage, "superseded": history}
            return UPDATED
        return CONFLICT

    def copy(self) -> "DataStore":
        return copy.deepcopy(self)

    # -- reads --------------------------------------------------------------------------------
    def table(self, name: str) -> dict[tuple, dict]:
        return self.tables.get(name, {})

    def get(self, table: str, key: tuple) -> dict | None:
        return self.table(table).get(key)

    def dma_ids(self) -> set[str]:
        return {k[0] for k in self.table("dma_master")}

    def zone_codes(self) -> set[str]:
        return {r["zone_code"] for r in self.table("dma_master").values()}

    def latest_metric(self, dma_id: str, at: datetime | None = None) -> dict | None:
        """Most recent metric observation for a DMA, at or before `at` if given."""
        rows = [r for (d, ts), r in self.table("dma_metrics").items() if d == dma_id and (at is None or ts <= at)]
        return max(rows, key=lambda r: r["ts"]) if rows else None

    def effective_metric_state(self, dma_id: str) -> dict | None:
        """Latest observation with any later flag overlays applied (Scenario C semantics)."""
        obs = self.latest_metric(dma_id)
        if obs is None:
            return None
        overlays = sorted(
            (o for (d, _), o in self.table("metric_flag_overlays").items() if d == dma_id and o["applies_at"] >= obs["ts"]),
            key=lambda o: o["applies_at"],
        )
        flags = list(obs.get("data_quality_flags", []))
        for o in overlays:
            flags += [f for f in o["data_quality_flags"] if f not in flags]
        if len(flags) > 1 and "ok" in flags:
            flags.remove("ok")
        sensors = [s for s in self.table("sensor_feed_status").values() if s["dma_id"] == dma_id]
        return {
            "dma_id": dma_id,
            "values_observed_at": obs["ts"],
            "metered_consumption_kl": obs.get("metered_consumption_kl"),
            "night_flow_kl_h": obs.get("night_flow_kl_h"),
            "inflow_kl": obs.get("inflow_kl"),
            "data_quality_flags": flags,
            "flags_applied_at": overlays[-1]["applies_at"] if overlays else None,
            "sensors": sorted(sensors, key=lambda s: s["sensor_id"]),
        }

    # -- export -------------------------------------------------------------------------------
    def snapshot(self) -> dict[str, object]:
        """Deterministic, JSON-ready view of the whole store."""
        out: dict[str, object] = {}
        for name in sorted(self.tables):
            rows = self.tables[name]
            out[f"tables/{name}"] = [
                {**jsonable(rows[k]), "_lineage": jsonable(self.lineage.get(name, {}).get(k, {}))}
                for k in sorted(rows, key=_sort_key)
            ]
        out["state/validation_labels"] = jsonable(
            sorted(self.validation_labels, key=lambda r: (r["table"], json.dumps(jsonable(r["key"]))))
        )
        out["state/ingest_status"] = jsonable(self.ingest_status)
        out["state/work_order_audit"] = jsonable(self.work_order_audit)
        return out

    def digest(self) -> str:
        blob = json.dumps(self.snapshot(), sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    def export(self, out_dir: Path) -> dict[str, str]:
        """Write one JSON file per table/state; returns sha256 per file."""
        digests = {}
        for name, payload in self.snapshot().items():
            path = out_dir / f"{name}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
            path.write_bytes(data)
            digests[f"{name}.json"] = hashlib.sha256(data).hexdigest()
        return digests
