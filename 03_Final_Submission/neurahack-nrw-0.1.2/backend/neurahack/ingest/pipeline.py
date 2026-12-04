"""Ingestion pipeline: baseline load, invalid-ingest test, scenario replay (A-E) and holdout validation.

Every input row ends up in exactly one bucket - accepted, updated, rejected (with reasons) or a
counted identical duplicate - and the run report asserts that (PDF section 12; no silent discard).
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from .coerce import coerce_row
from .config import INGEST_VERSION
from .issues import Issue, error, warning
from .logs import log_event
from .readers import FileLevelError, parse_csv_text, read_csv, read_json
from .report import RunReport, SourceReport, coverage, redact_row
from .rules import check_coordinates, check_rules, check_utc
from .schemas import SchemaRegistry, to_issue
from .sources import (
    BASELINE_FILES,
    BOUNDARIES_FILE,
    HOLDOUT_FILE,
    INVALID_TEST_FILE,
    SCENARIO_DESCRIPTIONS,
    SCENARIOS,
    SPECS,
    SourceSpec,
)
from .store import CONFLICT, DUPLICATE, UPDATED, DataStore, jsonable
from .timeutil import fmt_ts, parse_ts

GENERATED_ORIGIN = "generated"


class Ingestor:
    def __init__(self, data_dir: Path, run: RunReport, store: DataStore | None = None):
        self.data_dir = data_dir
        self.run = run
        self.store = store if store is not None else DataStore()
        self.reg = SchemaRegistry(data_dir / "schemas")
        self.touched_dmas: set[str] = set()

    def _schema(self, name: str) -> None:
        self.reg.schema(name)
        self.run.add_input(f"schemas/{name}")

    # -- CSV sources --------------------------------------------------------------------------
    def ingest_csv(self, table: str, rel: str, origin: str) -> SourceReport:
        spec = SPECS[table]
        self._schema(spec.schema_file)
        rep = self.run.source(rel, table, origin)
        self.run.add_input(rel)
        try:
            header, rows = read_csv(self.data_dir / rel)
        except FileLevelError as e:
            self.run.file_error(rep, e.code, e.message)
            return rep
        self.ingest_rows(spec, rep, rows, header, rel, origin)
        return rep

    def ingest_csv_text(self, table: str, text: str, label: str, origin: str) -> SourceReport:
        """Validate and ingest CSV content received over the API (same rules as files)."""
        spec = SPECS[table]
        self._schema(spec.schema_file)
        rep = self.run.source(label, table, origin)
        try:
            header, rows = parse_csv_text(text)
        except FileLevelError as e:
            self.run.file_error(rep, e.code, e.message)
            return rep
        self.ingest_rows(spec, rep, rows, header, label, origin)
        return rep

    def ingest_rows(
        self,
        spec: SourceSpec,
        rep: SourceReport,
        rows: list[tuple[object, dict]],
        header: list[str],
        rel: str,
        origin: str,
        pre_issues: dict | None = None,
        extra_lineage: dict | None = None,
    ) -> None:
        self._schema(spec.schema_file)
        props = self.reg.properties(spec.schema_file)
        ts_fields = self.reg.timestamp_fields(spec.schema_file)
        missing_cols = [c for c in self.reg.required(spec.schema_file) if c not in header]
        if missing_cols:
            rep.rows_read = len(rows)
            self.run.file_error(rep, "missing_required_columns",
                                f"required column(s) {missing_cols} absent from header", rows_affected=len(rows))
            return
        rep.unknown_columns = [c for c in header if c not in props]
        if rep.unknown_columns:
            log_event("unknown_columns_ignored", logging.WARNING, file=rel, columns=rep.unknown_columns)

        dma_ids, zones = self.store.dma_ids(), self.store.zone_codes()
        accepted: list[tuple[object, tuple]] = []
        for row_id, raw in rows:
            rep.rows_read += 1
            issues: list[Issue] = list((pre_issues or {}).get(row_id, []))
            if None in raw:
                issues.append(error("malformed_row_extra_fields", f"{len(raw[None])} value(s) beyond the header",
                                    None, "structure"))
            short = [k for k, v in raw.items() if k is not None and v is None]
            if short:
                issues.append(error("malformed_row_missing_fields", f"row ends before column(s) {short}", None,
                                    "structure"))
            clean = {k: v for k, v in raw.items() if k is not None and v is not None}
            redacted = redact_row(clean, spec.pii_fields)
            if any(i.is_error for i in issues):
                self.run.reject(rep, row_id, issues, redacted)
                continue

            doc, missing, notes = coerce_row(clean, props, spec.pipe_array_fields)
            rep.missing_values.update(missing)
            rep.normalizations.update(notes)
            issues += self.reg.validate(spec.schema_file, doc, spec.pii_fields)
            issues += check_utc(doc, ts_fields)
            issues += check_rules(spec, doc, dma_ids, zones)
            key = tuple(doc.get(k) for k in spec.key)
            if any(i.is_error for i in issues):
                self.run.reject(rep, row_id, issues, redacted, key)
                continue

            record = {
                k: (parse_ts(v) if k in ts_fields and isinstance(v, str) else v)
                for k, v in doc.items()
                if k not in spec.validation_only_fields
            }
            key = tuple(record.get(k) for k in spec.key)
            lineage = {"origin": origin, "source_file": rel, "source_row": row_id, "ingest_version": INGEST_VERSION,
                       **(extra_lineage or {}).get(row_id, {})}
            outcome = self.store.upsert(spec.table, key, record, lineage)
            if outcome == CONFLICT:
                prev = self.store.lineage[spec.table][key]
                issues.append(error(
                    "duplicate_key_conflict",
                    f"key {jsonable(key)} already loaded from {prev['source_file']} row {prev['source_row']} "
                    f"with different values",
                    ",".join(spec.key), "duplicate"))
                self.run.reject(rep, row_id, issues, redacted, key)
                continue
            if outcome == DUPLICATE:
                rep.duplicates_identical += 1
                log_event("duplicate_identical_skipped", file=rel, row=row_id, key=jsonable(key))
                continue
            rep.accepted += 1
            self.run.warn(rep, row_id, issues, key)
            for f in spec.validation_only_fields:
                if doc.get(f) is not None:
                    self.store.validation_labels.append({
                        "table": spec.table, "key": key, "field": f, "value": doc[f],
                        "origin": origin, "source_file": rel, "source_row": row_id,
                    })
            for f in ts_fields:
                if isinstance(record.get(f), datetime):
                    rep.note_timestamp(f, record[f])
            for f in spec.profile_fields:
                if record.get(f) is not None:
                    rep.note_values(f, record[f])
            for f in ("dma_id", "dma_id_hint"):
                if isinstance(record.get(f), str):
                    self.touched_dmas.add(record[f])
            accepted.append((row_id, key))
        self._post_batch(spec, rep, accepted)

    def _post_batch(self, spec: SourceSpec, rep: SourceReport, accepted: list[tuple[object, tuple]]) -> None:
        """Checks that need the whole batch: report duplicate_of links, DMA parent links."""
        if spec.table == "citizen_reports":
            reports = self.store.table("citizen_reports")
            for row_id, key in accepted:
                dup = reports[key].get("duplicate_of")
                if dup and dup == key[0]:
                    self.run.warn(rep, row_id, [warning("duplicate_of_self", "duplicate_of points to itself",
                                                        "duplicate_of", "referential")], key)
                elif dup and (dup,) not in reports:
                    self.run.warn(rep, row_id, [warning("duplicate_of_unresolved", f"duplicate_of={dup!r} not loaded",
                                                        "duplicate_of", "referential")], key)
        elif spec.table == "dma_master":
            ids = self.store.dma_ids()
            for row_id, key in accepted:
                parent = self.store.get("dma_master", key).get("parent_dma_id")
                if parent and parent not in ids:
                    self.run.warn(rep, row_id, [warning("unknown_parent_dma", f"parent_dma_id={parent!r} not in master",
                                                        "parent_dma_id", "referential")], key)

    # -- GeoJSON boundaries ------------------------------------------------------------------
    def ingest_boundaries(self, rel: str, origin: str) -> SourceReport:
        rep = self.run.source(rel, "dma_boundaries", origin)
        self.run.add_input(rel)
        try:
            doc = read_json(self.data_dir / rel)
        except FileLevelError as e:
            self.run.file_error(rep, e.code, e.message)
            return rep
        if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(
                doc.get("features"), list):
            self.run.file_error(rep, "geojson_not_feature_collection", "expected a GeoJSON FeatureCollection")
            return rep
        dma_ids = self.store.dma_ids()
        for i, feat in enumerate(doc["features"]):
            rep.rows_read += 1
            row = f"features[{i}]"
            props = (feat.get("properties") or {}) if isinstance(feat, dict) else {}
            geom = (feat.get("geometry") or {}) if isinstance(feat, dict) else {}
            dma = props.get("dma_id")
            issues = []
            if not isinstance(dma, str) or not dma:
                issues.append(error("schema_required", "properties.dma_id missing", "dma_id"))
            elif dma not in dma_ids:
                issues.append(error("unknown_dma_id", f"dma_id={dma!r} is not in dma_master", "dma_id", "referential"))
            issues += _check_geometry(geom)
            if any(i.is_error for i in issues):
                self.run.reject(rep, row, issues, {"dma_id": dma, "geometry_type": geom.get("type")}, dma)
                continue
            record = {"dma_id": dma, "name": props.get("name"), "geometry": geom}
            lineage = {"origin": origin, "source_file": rel, "source_row": row, "ingest_version": INGEST_VERSION}
            outcome = self.store.upsert("dma_boundaries", (dma,), record, lineage)
            if outcome == CONFLICT:
                self.run.reject(rep, row, [error("duplicate_key_conflict", f"second polygon for {dma}", "dma_id",
                                                 "duplicate")], {"dma_id": dma}, dma)
            elif outcome == DUPLICATE:
                rep.duplicates_identical += 1
            else:
                rep.accepted += 1
        return rep

    # -- Scenario C: pressure feed status ----------------------------------------------------
    def apply_pressure_feed_status(self, rel: str, origin: str) -> SourceReport:
        name = "pressure_feed_status.schema.json"
        self._schema(name)
        rep = self.run.source(rel, "pressure_feed_status", origin)
        self.run.add_input(rel)
        try:
            doc = read_json(self.data_dir / rel)
        except FileLevelError as e:
            self.run.file_error(rep, e.code, e.message)
            return rep

        item_issues: dict[tuple[str, int], list[Issue]] = {}
        top: list[Issue] = []
        for err in self.reg.raw_errors(name, doc):
            p = list(err.path)
            if len(p) >= 2 and p[0] in ("sensors", "dma_metric_overlay") and isinstance(p[1], int):
                item_issues.setdefault((p[0], p[1]), []).append(to_issue(err, skip_path=2))
            else:
                top.append(to_issue(err))
        if top:
            n = sum(len(doc.get(s) or []) for s in ("sensors", "dma_metric_overlay")
                    if isinstance(doc, dict) and isinstance(doc.get(s), list))
            rep.rows_read = n
            self.run.file_error(rep, "schema_invalid_document", "; ".join(i.message for i in top[:5]), n)
            return rep

        previous = self.store.ingest_status.get("global_ingest_status")
        self.store.ingest_status = {"global_ingest_status": doc["global_ingest_status"], "source": rel}
        self.run.event("global_ingest_status_set", value=doc["global_ingest_status"], previous=previous, source=rel)
        dma_ids = self.store.dma_ids()

        for i, s in enumerate(doc["sensors"]):
            rep.rows_read += 1
            row = f"sensors[{i}]"
            issues = list(item_issues.get(("sensors", i), []))
            if isinstance(s, dict):
                issues += check_utc(s, ["last_live_at"])
                if isinstance(s.get("dma_id"), str) and s["dma_id"] not in dma_ids:
                    issues.append(error("unknown_dma_id", f"dma_id={s['dma_id']!r} not in dma_master", "dma_id",
                                        "referential"))
            if any(x.is_error for x in issues):
                self.run.reject(rep, row, issues, s if isinstance(s, dict) else {"value": s},
                                s.get("sensor_id") if isinstance(s, dict) else None)
                continue
            record = {"sensor_id": s["sensor_id"], "dma_id": s["dma_id"], "feed_status": s["feed_status"],
                      "last_live_at": parse_ts(s["last_live_at"])}
            events = [e for e in self.store.table("pressure_events").values() if e.get("sensor_id") == s["sensor_id"]]
            if not events:
                issues.append(warning("sensor_not_in_pressure_events", f"{s['sensor_id']} has no pressure events",
                                      "sensor_id", "referential"))
            prev = self.store.get("sensor_feed_status", (s["sensor_id"],))
            prev_status = prev["feed_status"] if prev else (
                max(events, key=lambda e: e["ts_start"]).get("feed_status") if events else None)
            lineage = {"origin": origin, "source_file": rel, "source_row": row, "ingest_version": INGEST_VERSION}
            outcome = self.store.upsert("sensor_feed_status", (s["sensor_id"],), record, lineage, replace=True)
            if outcome == DUPLICATE:
                rep.duplicates_identical += 1
                continue
            if outcome == UPDATED:
                rep.updated += 1
            else:
                rep.accepted += 1
            self.touched_dmas.add(s["dma_id"])
            self.run.warn(rep, row, issues, s["sensor_id"])
            self.run.event("sensor_feed_status_applied", sensor_id=s["sensor_id"], dma_id=s["dma_id"],
                           feed_status=s["feed_status"], last_live_at=s["last_live_at"],
                           previous_feed_status=prev_status)

        for i, o in enumerate(doc["dma_metric_overlay"]):
            rep.rows_read += 1
            row = f"dma_metric_overlay[{i}]"
            issues = list(item_issues.get(("dma_metric_overlay", i), []))
            last = None
            if isinstance(o, dict):
                issues += check_utc(o, ["ts"])
                dma = o.get("dma_id")
                if isinstance(dma, str) and dma not in dma_ids:
                    issues.append(error("unknown_dma_id", f"dma_id={dma!r} not in dma_master", "dma_id", "referential"))
                applies_at = parse_ts(o.get("ts"))
                if not any(x.is_error for x in issues) and applies_at:
                    last = self.store.latest_metric(dma, at=applies_at)
                    if last is None:
                        issues.append(error(
                            "no_prior_observation",
                            "overlay carries flags only and there is no earlier observation whose values can be kept",
                            "dma_id", "competition_rule"))
            if any(x.is_error for x in issues):
                self.run.reject(rep, row, issues, o if isinstance(o, dict) else {"value": o},
                                o.get("dma_id") if isinstance(o, dict) else None)
                continue
            flags = list(o["data_quality_flags"])
            if "ok" in flags and len(set(flags)) > 1:
                issues.append(warning("contradictory_quality_flags", f"'ok' combined with {flags}",
                                      "data_quality_flags"))
            record = {
                "dma_id": o["dma_id"],
                "applies_at": applies_at,
                "data_quality_flags": flags,
                "values_observed_at": last["ts"],
                "retained_values": {k: last.get(k) for k in ("metered_consumption_kl", "night_flow_kl_h", "inflow_kl")},
            }
            lineage = {"origin": origin, "source_file": rel, "source_row": row, "ingest_version": INGEST_VERSION}
            outcome = self.store.upsert("metric_flag_overlays", (o["dma_id"], applies_at), record, lineage)
            if outcome == CONFLICT:
                self.run.reject(rep, row, [error("duplicate_key_conflict", "different flags already applied at this ts",
                                                 "ts", "duplicate")], o, o["dma_id"])
                continue
            if outcome == DUPLICATE:
                rep.duplicates_identical += 1
                continue
            rep.accepted += 1
            self.touched_dmas.add(o["dma_id"])
            self.run.warn(rep, row, issues, o["dma_id"])
            self.run.event("metric_flags_overlaid", dma_id=o["dma_id"], flags=flags, applies_at=applies_at,
                           values_observed_at=last["ts"])
        return rep

    # -- Scenario E: work order update -------------------------------------------------------
    def apply_work_order_update(self, rel: str, origin: str) -> SourceReport:
        name = "work_order_update.schema.json"
        self._schema(name)
        self._schema("work_orders.schema.json")
        rep = self.run.source(rel, "work_orders", origin)
        self.run.add_input(rel)
        try:
            doc = read_json(self.data_dir / rel)
        except FileLevelError as e:
            self.run.file_error(rep, e.code, e.message)
            return rep
        rep.rows_read = 1
        if not isinstance(doc, dict):
            self.run.reject(rep, "document", [error("schema_type", "expected a JSON object")], {"value": str(doc)[:80]})
            return rep
        issues = self.reg.validate(name, doc) + check_utc(doc, ["closed_at"])
        unknown = sorted(k for k in doc if k not in self.reg.properties(name))
        if unknown:
            issues.append(warning("unknown_fields_ignored",
                                  f"{unknown} not in the work_order_update schema; ignored so owner fields are preserved",
                                  None, "schema"))
        wo_id = doc.get("wo_id")
        current = self.store.get("work_orders", (wo_id,)) if isinstance(wo_id, str) else None
        if isinstance(wo_id, str) and current is None:
            issues.append(error("unknown_wo_id", f"wo_id={wo_id!r} has no existing work order to merge into",
                                "wo_id", "referential"))
        if any(i.is_error for i in issues):
            self.run.reject(rep, "document", issues, doc, wo_id)
            return rep

        merged = dict(current)
        for f in ("status", "closed_at", "resolution_code", "notes"):
            if f in doc:
                merged[f] = parse_ts(doc[f]) if f == "closed_at" and isinstance(doc[f], str) else doc[f]
        merged_issues = self.reg.validate("work_orders.schema.json", jsonable(merged))
        if merged["status"] == "closed" and not merged.get("closed_at"):
            merged_issues.append(warning("closed_without_closed_at", "status closed but no closed_at", "closed_at"))
        if any(i.is_error for i in merged_issues):
            self.run.reject(rep, "document", merged_issues, doc, wo_id)
            return rep
        if merged == current:
            rep.duplicates_identical += 1
            self.run.event("work_order_update_already_applied", wo_id=wo_id, source_file=rel)
            return rep

        changes = {
            f: {"from": jsonable(current.get(f)), "to": jsonable(merged.get(f))}
            for f in sorted(set(current) | set(merged))
            if current.get(f) != merged.get(f)
        }
        lineage = {"origin": origin, "source_file": rel, "source_row": "document", "ingest_version": INGEST_VERSION}
        self.store.upsert("work_orders", (wo_id,), merged, lineage, replace=True)
        rep.updated += 1
        audit = {
            "seq": len(self.store.work_order_audit) + 1,
            "wo_id": wo_id,
            "dma_id": merged["dma_id"],
            "action": "status_change" if "status" in changes else "update",
            "event_ts": merged.get("closed_at") if "closed_at" in changes else None,
            "changes": changes,
            "preserved": {"assignee_role": merged.get("assignee_role")},
            "source_file": rel,
            "origin": origin,
        }
        self.store.work_order_audit.append(audit)
        self.touched_dmas.add(merged["dma_id"])
        self.run.warn(rep, "document", issues + merged_issues, wo_id)
        self.run.event("work_order_updated", **audit)
        return rep


def _check_geometry(geom: dict) -> list[Issue]:
    gtype = geom.get("type") if isinstance(geom, dict) else None
    if gtype not in ("Polygon", "MultiPolygon"):
        return [error("geometry_type", f"expected Polygon/MultiPolygon, got {gtype!r}", "geometry", "consistency")]
    coords = geom.get("coordinates")
    polygons = [coords] if gtype == "Polygon" else coords
    if not isinstance(polygons, list) or not polygons:
        return [error("geometry_coordinates", "no coordinates", "geometry", "consistency")]
    for poly in polygons:
        for ring in poly if isinstance(poly, list) else [None]:
            if not isinstance(ring, list) or len(ring) < 4:
                return [error("geometry_ring", "ring needs at least 4 positions", "geometry", "consistency")]
            if ring[0] != ring[-1]:
                return [error("geometry_ring", "ring is not closed", "geometry", "consistency")]
            for pt in ring:
                if not (isinstance(pt, list) and len(pt) >= 2 and all(isinstance(c, (int, float)) for c in pt[:2])):
                    return [error("geometry_position", "position is not [lon, lat]", "geometry", "consistency")]
                bad = check_coordinates({"lon": pt[0], "lat": pt[1]})
                if bad:
                    return bad
    return []


# -- public entry points ----------------------------------------------------------------------
def load_baseline(data_dir: Path, run: RunReport | None = None, with_generated: bool = True) -> tuple[DataStore, RunReport]:
    """Load samples/ (PDF section 12, responsibility 1), then the labelled generated history."""
    run = run or RunReport("baseline", data_dir)
    ing = Ingestor(data_dir, run)
    for table, rel in BASELINE_FILES:
        rep = ing.ingest_csv(table, rel, "official_sample")
        if table == "dma_master" and rep.accepted == 0:
            run.checks["aborted"] = "dma_master could not be loaded; other files depend on it"
            for t, r in BASELINE_FILES[1:]:
                run.file_error(run.source(r, t, "official_sample"), "skipped_dma_master_unavailable",
                               "not loaded because dma_master failed")
            return ing.store, run
    ing.ingest_boundaries(BOUNDARIES_FILE, "official_sample")
    if with_generated:
        from ..datagen.history import ingest_generated_history

        ingest_generated_history(ing)
    run.checks["coverage"] = coverage(ing.store)
    return ing.store, run


def run_invalid_ingest_test(data_dir: Path, base: DataStore) -> tuple[DataStore, RunReport]:
    """PDF section 12: run invalid_ingest.csv separately; every row must be rejected and logged."""
    run = RunReport("invalid_ingest_test", data_dir)
    store = base.copy()
    before = store.digest()
    ing = Ingestor(data_dir, run, store)
    table, rel = INVALID_TEST_FILE
    rep = ing.ingest_csv(table, rel, "invalid_ingest_test")
    unchanged = store.digest() == before
    run.checks["invalid_ingest_test"] = {
        "rows_read": rep.rows_read,
        "rows_rejected": rep.rejected,
        "rows_admitted": rep.accepted + rep.updated + rep.duplicates_identical,
        "store_unchanged": unchanged,
        "passed": rep.rows_read > 0 and rep.rejected == rep.rows_read and unchanged and not rep.file_errors,
        "rejections": [
            {"row": r["row"], "codes": sorted({e["code"] for e in r["errors"]})}
            for r in run.rejections if r["file"] == rel
        ],
    }
    return store, run


def apply_scenario(ing: Ingestor, scenario_id: str) -> dict:
    sid = scenario_id.upper()
    if sid not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario_id!r}; expected one of {sorted(SCENARIOS)}")
    origin = f"scenario_{sid}"
    ing.touched_dmas = set()
    reports = []
    for kind, table, rel in SCENARIOS[sid]:
        if kind == "csv":
            reports.append(ing.ingest_csv(table, rel, origin))
        elif kind == "pressure_feed_status":
            reports.append(ing.apply_pressure_feed_status(rel, origin))
        else:
            reports.append(ing.apply_work_order_update(rel, origin))
    summary = {
        "scenario": sid,
        "description": SCENARIO_DESCRIPTIONS[sid],
        "files": [r.file for r in reports],
        "rejected": sum(r.rejected for r in reports),
        "file_errors": sum(len(r.file_errors) for r in reports),
        "affected_dmas": sorted(ing.touched_dmas),
        "rank_refresh_required": bool(ing.touched_dmas),
    }
    ing.run.event("scenario_applied", **summary)
    return summary


def replay_scenarios(data_dir: Path, scenario_ids: list[str], base: DataStore) -> tuple[DataStore, RunReport]:
    """Apply scenarios in order on a copy of the baseline (judges may replay B and C together)."""
    name = "scenario_" + "_".join(s.upper() for s in scenario_ids)
    run = RunReport(name, data_dir)
    ing = Ingestor(data_dir, run, base.copy())
    run.checks["base_store_digest"] = base.digest()
    run.checks["scenarios"] = [apply_scenario(ing, s) for s in scenario_ids]
    return ing.store, run


def load_holdout(data_dir: Path, base: DataStore) -> tuple[DataStore, RunReport]:
    """PDF section 12: apply holdout_injection.csv as a partial input to a documented test,
    supplying the fields a complete metric record needs. Runs on a copy - never the main store.

    Supplied fields: metered_consumption_kl and inflow_kl are carried forward from the DMA's last
    earlier observation, and the row is flagged `estimated`. Recorded in lineage.supplied_fields.
    """
    run = RunReport("holdout_validation", data_dir)
    ing = Ingestor(data_dir, run, base.copy())
    spec = SPECS["dma_metrics"]
    rep = run.source(HOLDOUT_FILE, "dma_metrics", "holdout_validation")
    run.add_input(HOLDOUT_FILE)
    try:
        header, rows = read_csv(data_dir / HOLDOUT_FILE)
    except FileLevelError as e:
        run.file_error(rep, e.code, e.message)
        return ing.store, run
    needed = [c for c in ("dma_id", "ts", "night_flow_kl_h") if c not in header]
    if needed:
        rep.rows_read = len(rows)
        run.file_error(rep, "missing_required_columns", f"holdout file lacks {needed}", len(rows))
        return ing.store, run

    completed, pre, extra = [], {}, {}
    dma_ids = ing.store.dma_ids()
    for line_no, raw in rows:
        row = {k: raw.get(k) or "" for k in ("dma_id", "ts", "night_flow_kl_h", "ground_truth_tag")}
        dma, ts = row["dma_id"].strip(), parse_ts(row["ts"].strip())
        extra[line_no] = {"holdout_note": raw.get("notes_for_team_validation"),
                          "supplied_fields": [], "supply_method": "carry_forward_last_observation"}
        last = ing.store.latest_metric(dma, at=ts) if ts and dma in dma_ids else None
        if last is not None and last["ts"] < ts:
            row["metered_consumption_kl"] = str(last["metered_consumption_kl"])
            if last.get("inflow_kl") is not None:
                row["inflow_kl"] = str(last["inflow_kl"])
            row["data_quality_flags"] = "estimated"
            extra[line_no]["supplied_fields"] = ["metered_consumption_kl", "inflow_kl", "data_quality_flags"]
            extra[line_no]["supplied_from_observation_ts"] = fmt_ts(last["ts"])
        elif ts and dma in dma_ids:
            pre[line_no] = [error("no_prior_observation", "no earlier observation to supply missing fields from",
                                  "dma_id", "consistency")]
        completed.append((line_no, row))
    header2 = ["dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h", "inflow_kl", "data_quality_flags",
               "ground_truth_tag"]
    ing.ingest_rows(spec, rep, completed, header2, HOLDOUT_FILE, "holdout_validation", pre, extra)
    run.checks["holdout"] = {"rows_read": rep.rows_read, "accepted": rep.accepted, "rejected": rep.rejected,
                             "note": "validation-only copy of the store; never merged into the main store"}
    return ing.store, run
