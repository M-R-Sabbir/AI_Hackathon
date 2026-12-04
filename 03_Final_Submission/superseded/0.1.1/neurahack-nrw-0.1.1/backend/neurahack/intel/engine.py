"""Runs the roles with failure isolation, then fusion (or the fallback ranker), ranking and crew allocation.

Each role is a separate module and a separate, timed, try/except-guarded stage, so "one role
down" (PDF section 10) degrades to fusing the remaining roles with the gap surfaced.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Callable

from ..ingest.store import DataStore
from ..ingest.timeutil import fmt_ts
from . import hydraulic, impact, reports, temporal
from .common import MODEL_VERSIONS, POLICY_VERSION, REPORT_WINDOW_HOURS, ROLES, data_clock
from .explain import explain
from .fusion import fallback_rank, fuse

log = logging.getLogger("neurahack.intel")


class Engine:
    def __init__(self) -> None:
        self.disabled_roles: set[str] = set()
        self.fusion_available = True
        # Test hook: inject a failure into a role to exercise the "role down" path.
        self.fault_injection: dict[str, Callable[[], None]] = {}

    def _run_role(self, role: str, fn: Callable[[], object], health: dict, unavailable: set[str]) -> object | None:
        if role in self.disabled_roles:
            health[role] = {"status": "disabled", "detail": "disabled by operator (resilience demo)"}
            unavailable.add(role)
            return None
        start = time.perf_counter()
        try:
            if role in self.fault_injection:
                self.fault_injection[role]()
            out = fn()
            health[role] = {"status": "ok", "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                            "version": MODEL_VERSIONS[role]}
            return out
        except Exception as e:  # role isolation: one failing role must not take down the queue
            health[role] = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
            unavailable.add(role)
            log.error("role_failed", extra={"fields": {"role": role, "error": f"{type(e).__name__}: {e}"}})
            return None

    def compute(self, store: DataStore, crew_load: dict[str, int] | None = None,
                case_crews: dict[str, str] | None = None) -> dict:
        as_of = data_clock(store)
        if as_of is None:
            return {"as_of": None, "items": [], "mode": "empty", "role_health": {}, "unmapped_reports": [],
                    "crew_plan": [], "policy_version": POLICY_VERSION, "model_versions": MODEL_VERSIONS}
        dmas = sorted(store.dma_ids())
        health: dict[str, dict] = {}
        unavailable: set[str] = set()

        t_res = self._run_role("temporal", lambda: {d: temporal.analyze(store, d, as_of) for d in dmas}, health,
                               unavailable) or {}
        h_res = self._run_role("hydraulic", lambda: {d: hydraulic.analyze(store, d, as_of) for d in dmas}, health,
                               unavailable) or {}
        rep_out = self._run_role("reports", lambda: reports.analyze_all(store, as_of), health, unavailable)
        r_res, mapped = rep_out if rep_out else ({}, [])
        i_res = self._run_role("impact", lambda: {d: impact.analyze(store, d, as_of, t_res.get(d)) for d in dmas},
                               health, unavailable) or {}

        mode = "normal"
        items: list[dict] = []
        reason = None
        if not self.fusion_available:
            reason = "fusion/model service marked unavailable (resilience demo)"
        else:
            try:
                for d in dmas:
                    roles = {"temporal": t_res.get(d), "hydraulic": h_res.get(d), "reports": r_res.get(d),
                             "impact": i_res.get(d)}
                    items.append(fuse(store, d, roles, unavailable, as_of))
            except Exception as e:
                reason = f"fusion failed: {type(e).__name__}: {e}"
                log.error("fusion_failed", extra={"fields": {"error": reason}})
        if reason:
            mode = "fallback"
            window = [m for m in mapped if (as_of - m["ts"]).total_seconds() <= REPORT_WINDOW_HOURS * 3600]
            items = [fallback_rank(store, d, as_of, sum(1 for m in window if m["dma_id"] == d), reason) for d in dmas]
            health["fusion"] = {"status": "unavailable", "detail": reason}
        else:
            health["fusion"] = {"status": "ok", "version": POLICY_VERSION}

        items.sort(key=lambda it: (-it["priority_score"], it["dma_id"]))
        plan = allocate_crews(items, store, crew_load or {}, case_crews or {})
        for rank, it in enumerate(items, 1):
            it["rank"] = rank
            it["explanation"] = explain(it, rank, store)
        if mode == "normal" and any(it["mode"] == "degraded" for it in items):
            mode = "degraded"
        return {
            "as_of": fmt_ts(as_of),
            "mode": mode,
            "global_ingest_status": store.ingest_status.get("global_ingest_status"),
            "policy_version": POLICY_VERSION if mode != "fallback" else "fallback-ranker-1.0",
            "model_versions": MODEL_VERSIONS,
            "role_health": health,
            "degraded_dmas": [it["dma_id"] for it in items if it["mode"] == "degraded"],
            "review_required_count": sum(1 for it in items if it["review_required"]),
            "items": items,
            "crew_plan": plan,
            "unmapped_reports": [_report_view(m) for m in mapped if m["needs_review"]],
            "reports": [_report_view(m) for m in mapped],
        }


def _report_view(m: dict) -> dict:
    keep = ("report_id", "channel", "text", "language_label", "language_detected", "language_label_mismatch",
            "complaint_types", "dma_id", "mapping_method", "mapping_confidence", "needs_review", "review_reason",
            "duplicate_of", "cluster", "dedup_links")
    out = {k: m.get(k) for k in keep}
    out["ts"] = fmt_ts(m["ts"])
    return out


def allocate_crews(items: list[dict], store: DataStore, crew_load: dict[str, int],
                   case_crews: dict[str, str] | None = None) -> list[dict]:
    """Crew-limit constraint (PDF section 1: 'taking SLA, critical sites and crew limits into account').

    Walks the ranked queue and suggests an available crew of the needed type with spare capacity
    (max_jobs_per_shift minus active cases already assigned). Suggestions only - a human assigns.
    A DMA whose active case already holds a crew keeps that crew and uses no extra slot.
    """
    case_crews = case_crews or {}
    crews = sorted(store.table("crews").values(), key=lambda c: c["crew_id"])
    remaining = {c["crew_id"]: (c.get("max_jobs_per_shift") or 1) - crew_load.get(c["crew_id"], 0) for c in crews}
    plan = []
    for it in items:
        need = it["next_step"].get("crew_type")
        if not need or it["mode"] == "fallback":
            it["crew_suggestion"] = None
            continue
        held = case_crews.get(it["dma_id"])
        if held:
            crew = store.get("crews", (held,)) or {}
            it["crew_suggestion"] = {"crew_id": held, "crew_name": crew.get("crew_name"), "crew_type": crew.get("crew_type"),
                                     "assignee_role": crew.get("assignee_role"),
                                     "note": "already assigned through the active case"}
            plan.append({"dma_id": it["dma_id"], "crew_id": held, "review_required": it["review_required"],
                         "via_case": True})
            it["factors"].append({"name": "Crew availability (constraint)", "value": f"{held} (assigned via case)"})
            continue
        zone = it["zone_code"]
        cands = [c for c in crews if c["status"] == "available" and c["crew_type"] == need and remaining[c["crew_id"]] > 0]
        cands.sort(key=lambda c: (c.get("base_zone_code") != zone, c["crew_id"]))
        if cands:
            c = cands[0]
            remaining[c["crew_id"]] -= 1
            it["crew_suggestion"] = {"crew_id": c["crew_id"], "crew_name": c["crew_name"], "crew_type": need,
                                     "assignee_role": c.get("assignee_role"),
                                     "slots_left_after": remaining[c["crew_id"]],
                                     "note": "suggestion only - requires coordinator approval"}
            plan.append({"dma_id": it["dma_id"], "crew_id": c["crew_id"], "review_required": it["review_required"]})
        else:
            busy = [c["crew_id"] for c in crews if c["crew_type"] == need]
            it["crew_suggestion"] = {"crew_id": None, "crew_type": need,
                                     "note": f"No available {need} crew with spare capacity "
                                             f"(crews of this type: {', '.join(busy) or 'none'}); queued"}
        it["factors"].append({"name": "Crew availability (constraint)",
                              "value": it["crew_suggestion"]["crew_id"] or "none available"})
    return plan
