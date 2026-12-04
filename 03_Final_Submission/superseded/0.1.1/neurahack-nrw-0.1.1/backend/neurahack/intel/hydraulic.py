"""Role R2 - Hydraulic / stress (PDF section 7: pressure vs demand; work-order age; hybrid rules).

Inputs: pressure events, per-sensor feed status (Scenario C), open work orders.
Feed freshness drives this role's confidence: a stale or offline pressure feed means we cannot
claim the network is (or is not) under pressure stress (PDF section 3: no high confidence on stale data).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..ingest.store import DataStore
from ..ingest.timeutil import fmt_ts
from .common import Evidence, RoleResult, clip

SEVERITY = {"low": 0.3, "medium": 0.6, "high": 1.0}
WO_TYPE = {"suspected_leak": 1.0, "pressure_survey": 0.7, "meter_audit": 0.2, "illegal_connection_review": 0.0}
WO_PRIORITY = {"high": 1.0, "medium": 0.7, "low": 0.4}
ACTIVE_WO = {"open", "assigned", "in_progress", "escalated"}
FEED_CONFIDENCE = {"live": 0.85, "stale": 0.35, "offline": 0.2, "unknown": 0.5}


def feed_state(store: DataStore, dma_id: str, as_of: datetime) -> dict:
    sensors = [s for s in store.table("sensor_feed_status").values() if s["dma_id"] == dma_id]
    if sensors:
        worst = max(sensors, key=lambda s: ["live", "stale", "offline"].index(s["feed_status"]))
        delay = (as_of - worst["last_live_at"]).total_seconds() / 60
        return {"feed_status": worst["feed_status"], "sensor_id": worst["sensor_id"],
                "last_live_at": worst["last_live_at"], "delay_min": round(max(delay, 0.0)), "source": "sensor_feed_status"}
    events = [e for e in store.table("pressure_events").values() if e["dma_id"] == dma_id and e["ts_start"] <= as_of]
    if events:
        e = max(events, key=lambda e: e["ts_start"])
        return {"feed_status": e.get("feed_status", "unknown"), "sensor_id": e.get("sensor_id"),
                "last_live_at": None, "delay_min": None, "source": f"pressure_events {e['event_id']}"}
    return {"feed_status": "unknown", "sensor_id": None, "last_live_at": None, "delay_min": None,
            "source": "no pressure telemetry for this DMA"}


def analyze(store: DataStore, dma_id: str, as_of: datetime) -> RoleResult:
    ev: list[Evidence] = []
    caveats: list[str] = []
    patterns: list[str] = []

    event_score = 0.0
    for e in store.table("pressure_events").values():
        if e["dma_id"] != dma_id or e["ts_start"] > as_of:
            continue
        end = e.get("ts_end")
        active = end is None or end >= as_of - timedelta(hours=6)
        recent = e["ts_start"] >= as_of - timedelta(hours=24)
        if not (active or recent):
            continue
        w = SEVERITY[e["severity"]] * (1.0 if active else 0.6)
        event_score = max(event_score, w)
        state = "ongoing" if end is None else f"ended {fmt_ts(end)}"
        ev.append(Evidence("Pressure event", f"{e['severity']} at {e['pressure_kpa']} kPa since {fmt_ts(e['ts_start'])} ({state})",
                           f"pressure_events {e['event_id']}",
                           {"event_id": e["event_id"], "severity": e["severity"], "pressure_kpa": e["pressure_kpa"]}))
    if event_score:
        patterns.append("low_pressure_event")

    wo_score = 0.0
    for w in store.table("work_orders").values():
        if w["dma_id"] != dma_id or w["status"] not in ACTIVE_WO or w["opened_at"] > as_of:
            continue
        age_d = (as_of - w["opened_at"]).total_seconds() / 86400
        s = WO_TYPE.get(w["type"], 0.0) * clip(age_d / 14) * WO_PRIORITY.get(w.get("priority_hint") or "low", 0.4)
        wo_score = max(wo_score, s)
        ev.append(Evidence("Open work order", f"{w['wo_id']} {w['type']} ({w['status']}) open {age_d:.1f} d",
                           f"work_orders {w['wo_id']}",
                           {"wo_id": w["wo_id"], "type": w["type"], "age_days": round(age_d, 1),
                            "sla_hours_remaining": w.get("sla_hours_remaining")}))
    if wo_score >= 0.4:
        patterns.append("aging_open_work")

    feed = feed_state(store, dma_id, as_of)
    conf = FEED_CONFIDENCE.get(feed["feed_status"], 0.5)
    ev.append(Evidence("Pressure feed", f"{feed['feed_status']}" + (
        f", last live {fmt_ts(feed['last_live_at'])} ({feed['delay_min']} min before data clock)"
        if feed["last_live_at"] else ""), feed["source"], {"feed_status": feed["feed_status"]}))
    if feed["feed_status"] in ("stale", "offline"):
        patterns.append(f"pressure_feed_{feed['feed_status']}")
        caveats.append(f"Pressure feed {feed['feed_status']} since {fmt_ts(feed['last_live_at'])}"
                       f" ({feed['delay_min']} min); hydraulic view may be out of date.")
    elif feed["feed_status"] == "unknown":
        caveats.append("No pressure telemetry for this DMA; absence of pressure events is not evidence of normal pressure.")

    score = 1 - (1 - event_score) * (1 - 0.6 * wo_score)
    flat = event_score == 0 and feed["feed_status"] == "live"
    return RoleResult("hydraulic", dma_id, score, conf, patterns, ev, caveats, data_as_of=feed["last_live_at"],
                      details={"event_score": round(event_score, 3), "work_order_score": round(wo_score, 3),
                               "pressure_flat": flat, **{k: v for k, v in feed.items()}})
