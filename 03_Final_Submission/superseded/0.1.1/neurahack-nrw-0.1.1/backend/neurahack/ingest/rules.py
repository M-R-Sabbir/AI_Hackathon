"""Checks beyond the JSON schemas: UTC timestamps, referential integrity and logical consistency.

Each Issue records its `source` so official rules and our own additions stay distinguishable.
"""
from __future__ import annotations

from .issues import Issue, error, warning
from .sources import SourceSpec
from .timeutil import is_utc, parse_ts


def _num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_utc(doc: dict, ts_fields: list[str]) -> list[Issue]:
    """PDF section 12: 'All timestamps are UTC (Z).'"""
    out = []
    for f in ts_fields:
        dt = parse_ts(doc.get(f))
        if dt is not None and not is_utc(dt):
            out.append(error("timestamp_not_utc", f"{f} must be UTC (Z); got {doc[f]!r}", f, "competition_rule"))
    return out


def check_coordinates(doc: dict, lat_f: str = "lat", lon_f: str = "lon") -> list[Issue]:
    out = []
    lat, lon = doc.get(lat_f), doc.get(lon_f)
    if _num(lat) and not -90 <= lat <= 90:
        out.append(error("coordinate_out_of_range", f"{lat_f} outside [-90, 90]", lat_f, "consistency"))
    if _num(lon) and not -180 <= lon <= 180:
        out.append(error("coordinate_out_of_range", f"{lon_f} outside [-180, 180]", lon_f, "consistency"))
    return out


def check_rules(spec: SourceSpec, doc: dict, dma_ids: set[str], zone_codes: set[str]) -> list[Issue]:
    """May clear unknown hint fields in `doc` (recorded as a warning, never silently)."""
    out: list[Issue] = []

    for f in spec.dma_ref_fields:
        v = doc.get(f)
        if isinstance(v, str) and v not in dma_ids:
            out.append(error("unknown_dma_id", f"{f}={v!r} is not in dma_master", f, "referential"))

    for f in spec.dma_hint_fields:
        v = doc.get(f)
        if isinstance(v, str) and v not in dma_ids:
            out.append(
                warning(
                    "unknown_dma_hint_cleared",
                    f"{f}={v!r} is not in dma_master; cleared so the report is mapped by landmark/text instead",
                    f,
                    "referential",
                )
            )
            doc[f] = None

    table = spec.table
    if table == "dma_metrics":
        out += _metric_consistency(doc)
    elif table == "pressure_events":
        start, end = parse_ts(doc.get("ts_start")), parse_ts(doc.get("ts_end"))
        if start and end and end < start:
            out.append(error("end_before_start", "ts_end is earlier than ts_start", "ts_end", "consistency"))
    elif table == "crews":
        start, end = parse_ts(doc.get("shift_start")), parse_ts(doc.get("shift_end"))
        if start and end and end <= start:
            out.append(error("end_before_start", "shift_end is not after shift_start", "shift_end", "consistency"))
        zone = doc.get("base_zone_code")
        if isinstance(zone, str) and zone_codes and zone not in zone_codes:
            out.append(
                warning("unknown_zone_code", f"base_zone_code={zone!r} matches no dma_master zone_code",
                        "base_zone_code", "referential")
            )
    elif table == "dma_master":
        out += check_coordinates(doc, "centroid_lat", "centroid_lon")
    elif table in ("critical_sites", "landmark_gazetteer"):
        out += check_coordinates(doc)
    elif table == "citizen_reports":
        out += _report_coordinates(doc)
    return out


def _metric_consistency(doc: dict) -> list[Issue]:
    out: list[Issue] = []
    nf, inflow, cons = doc.get("night_flow_kl_h"), doc.get("inflow_kl"), doc.get("metered_consumption_kl")
    flags = doc.get("data_quality_flags")
    flags = flags if isinstance(flags, list) else []

    if inflow is None and "inflow_kl" not in doc:
        out.append(warning("inflow_missing", "inflow_kl absent; apparent loss cannot be computed for this row",
                           "inflow_kl"))
    # README: "Night flow stays below average hourly inflow (inflow_kl / 24) in every row."
    if _num(nf) and _num(inflow) and nf >= inflow / 24:
        out.append(warning("night_flow_exceeds_avg_hourly_inflow",
                           f"night_flow_kl_h={nf} >= inflow_kl/24={inflow / 24:.2f}", "night_flow_kl_h",
                           "competition_rule"))
    # README: negative apparent loss is the billing_batch artifact signature; unexplained otherwise.
    if _num(inflow) and _num(cons) and inflow - cons < 0 and "billing_batch" not in flags:
        out.append(warning("negative_apparent_loss_without_billing_flag",
                           f"inflow_kl - metered_consumption_kl = {inflow - cons:.1f} without a billing_batch flag",
                           "metered_consumption_kl"))
    if "ok" in flags and len(set(flags)) > 1:
        out.append(warning("contradictory_quality_flags", f"'ok' combined with other flags: {flags}",
                           "data_quality_flags"))
    if len(flags) != len(set(flags)):
        out.append(warning("repeated_quality_flags", f"repeated tokens in {flags}", "data_quality_flags"))
    return out


def _report_coordinates(doc: dict) -> list[Issue]:
    """Citizen reports are kept even with bad coordinates: the location is cleared and mapped by text later."""
    lat, lon = doc.get("lat"), doc.get("lon")
    if (lat is None) != (lon is None):
        doc["lat"] = doc["lon"] = None
        return [warning("partial_coordinates_cleared", "only one of lat/lon present; both cleared", "lat")]
    if _num(lat) and _num(lon) and not (-90 <= lat <= 90 and -180 <= lon <= 180):
        doc["lat"] = doc["lon"] = None
        return [warning("coordinates_out_of_range_cleared", "lat/lon out of range; both cleared", "lat")]
    return []
