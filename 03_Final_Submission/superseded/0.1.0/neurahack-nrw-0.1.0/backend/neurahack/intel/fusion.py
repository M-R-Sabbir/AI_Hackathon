"""Fusion policy layer (PDF section 7, mandatory) and fallback ranker (PDF section 10).

The policy combines role outputs transparently:
  suspicion = 1 - (1 - 0.9*E_temporal) * (1 - 0.6*E_hydraulic) * (1 - 0.5*E_reports)
      where E_role = role score x role confidence (after policy adjustments)
  priority  = 100 * suspicion * (0.5 + 0.5 * impact)
then applies named, logged rules that handle conflict and uncertainty:
  P1 role_gap              a role is down/disabled -> fuse the rest, surface the gap, lower confidence
  P2 degraded_feed         stale/offline pressure feed or stale metric flags -> cap confidence, review
  P3 billing_artifact      billing-batch signature -> physical-loss hypothesis not supported; meter review
  P4 reports_vs_scada      report cluster but flat metrics and flat pressure -> verification-first,
                           hydraulic confidence halved, confidence capped (PDF section 7 example)
  P5 multi_cause           night-flow uplift and consumption increase together -> multi-cause narrative
  P6 corroborated          physical pattern agrees with reports or pressure -> modest confidence boost
Confidence is capped at 0.85 overall: the platform never claims certainty. It never auto-dispatches.
"""
from __future__ import annotations

from datetime import datetime

from ..ingest.store import DataStore
from ..ingest.timeutil import fmt_ts
from .common import POLICY_VERSION, RoleResult, clip
from .impact import WEIGHTS as IMPACT_WEIGHTS
from .impact import sla_factor

ROLE_WEIGHT = {"temporal": 0.9, "hydraulic": 0.6, "reports": 0.5}
CONF_CAP = 0.85
STALE_CAP, OFFLINE_CAP, VERIFY_CAP = 0.45, 0.35, 0.5
ROLE_LABEL = {"temporal": "Temporal / NRW anomaly", "hydraulic": "Hydraulic / stress", "reports": "Citizen reports",
              "impact": "Impact ranker"}

NEXT_STEPS = {
    "acoustic_verify": ("Acoustic crew - verify suspected leak before any excavation", "acoustic_survey"),
    "meter_review": ("Meter / billing data review with the billing team - no field dispatch needed", "meter_audit"),
    "verify_reports": ("Verification first: call back reporters or do a site check before dispatching repair; "
                       "SCADA/metrics show no matching change", "acoustic_survey"),
    "pressure_survey": ("Pressure survey to confirm the low-pressure event", "pressure_survey"),
    "monitor": ("Monitor - no dispatch recommended on current evidence", None),
}


def band(conf: float) -> str:
    return "high" if conf >= 0.7 else "medium" if conf >= 0.45 else "low"


def fuse(store: DataStore, dma_id: str, roles: dict[str, RoleResult | None], unavailable: set[str],
         as_of: datetime) -> dict:
    t, h, r, imp = (roles.get(k) for k in ("temporal", "hydraulic", "reports", "impact"))
    rules: list[dict] = []
    conflicts: list[dict] = []
    caveats: list[str] = []
    human: list[str] = ["Approve or change the crew assignment - the platform never dispatches automatically."]
    td = t.details if t else {}
    billing, physical, demand = td.get("billing_artifact", False), td.get("physical_pattern", False), td.get(
        "demand_increase", False)
    conf = {k: v.confidence for k, v in (("temporal", t), ("hydraulic", h), ("reports", r)) if v is not None}

    # P4 - reports spike while SCADA stays flat -> verification first, lower hydraulic confidence.
    reports_strong = r is not None and r.details.get("unique_incidents", 0) >= 3
    metrics_flat = t is not None and t.score < 0.2 and not billing
    pressure_flat = h is None or h.details.get("pressure_flat", False)
    verification_first = reports_strong and metrics_flat and pressure_flat
    if verification_first:
        if "hydraulic" in conf:
            conf["hydraulic"] *= 0.5
        conflicts.append({
            "rule": "P4 reports_vs_scada",
            "description": f"{r.details['raw_count']} reports ({r.details['unique_incidents']} unique) in the last 6 h, "
                           f"but night flow is {td.get('night_flow_uplift_pct', 0):+.1f}% vs baseline and no pressure event.",
            "effect": "verification-first; hydraulic confidence halved; overall confidence capped at 0.5",
        })
        human.append("Decide whether the report cluster reflects a real supply problem (field check) or repetition.")

    ev = {k: (roles[k].score * conf[k]) if roles.get(k) is not None else 0.0 for k in ROLE_WEIGHT}
    if billing and not physical:
        ev["temporal"] = 0.0
    suspicion = 1.0
    for k, w in ROLE_WEIGHT.items():
        suspicion *= 1 - w * ev[k]
    suspicion = 1 - suspicion
    impact = imp.score if imp is not None else 0.5
    priority = 100 * suspicion * (0.5 + 0.5 * impact)

    contrib = {k: ROLE_WEIGHT[k] * ev[k] for k in ROLE_WEIGHT if k in conf}
    total = sum(contrib.values())
    overall = (sum(conf[k] * c for k, c in contrib.items()) / total) if total > 1e-9 else (
        sum(conf.values()) / len(conf) if conf else 0.2)

    # P1 - missing roles
    for role in sorted(unavailable):
        overall *= 0.85
        rules.append({"rule": "P1 role_gap", "detail": f"{ROLE_LABEL.get(role, role)} unavailable; fused remaining roles"})
        caveats.append(f"{ROLE_LABEL.get(role, role)} role is unavailable - this assessment lacks that signal.")
    if unavailable:
        human.append("A required signal is missing; review manually before acting.")

    # P2 - degraded feeds
    feed = h.details.get("feed_status") if h else "unknown"
    stale_flags = sorted(set(td.get("flags", [])) & {"stale", "estimated"})
    degraded = feed in ("stale", "offline") or bool(stale_flags)
    rank_basis = None
    caps: list[float] = []
    if degraded:
        cap = OFFLINE_CAP if feed == "offline" else STALE_CAP
        caps.append(cap)
        rank_basis = h.details.get("last_live_at") if h and h.details.get("last_live_at") else (t.data_as_of if t else None)
        rules.append({"rule": "P2 degraded_feed",
                      "detail": f"pressure feed {feed}; metric flags {stale_flags or 'none'}; confidence capped at {cap}"})
        if h and h.details.get("last_live_at"):
            caveats.append(f"Pressure feed {feed}: last live {fmt_ts(h.details['last_live_at'])}, "
                           f"{h.details.get('delay_min')} min before the data clock (rank basis frozen at last live data).")
        if stale_flags and t:
            caveats.append(f"Metric values are last known readings from {fmt_ts(t.data_as_of)} flagged "
                           f"{'/'.join(stale_flags)} - not current measurements.")
        human.append("Decide whether to wait for live data or verify conditions manually.")

    # P3 - billing artifact
    if billing:
        rules.append({"rule": "P3 billing_artifact",
                      "detail": "consumption rose without inflow (apparent loss negative or billing_batch flag)"})
        if not physical:
            human.append("Confirm the billing batch with the billing/CIS team; record as a false-positive pattern if so.")

    # P5 - multi-cause
    if physical and demand:
        rules.append({"rule": "P5 multi_cause",
                      "detail": "night-flow uplift (possible physical loss) while metered consumption also rose (demand)"})
        conflicts.append({"rule": "P5 multi_cause",
                          "description": "Consumption and inflow rose (demand, e.g. heat) and night flow also rose - "
                                         "demand alone does not raise night flow, so both causes may apply.",
                          "effect": "multi-cause narrative; leak verification still recommended"})

    # P6 - corroboration
    if physical and ((r is not None and r.score >= 0.3) or (h is not None and h.score >= 0.3)) and not verification_first:
        overall = min(overall + 0.1, CONF_CAP)
        rules.append({"rule": "P6 corroborated", "detail": "physical pattern agrees with reports and/or pressure; +0.1"})

    # Caps are applied last so no boost can lift confidence above a degraded/conflict cap.
    if verification_first:
        caps.append(VERIFY_CAP)
    overall = clip(min([overall, CONF_CAP, *caps]), 0.05, CONF_CAP)
    cband = band(overall)

    # Hypothesis and next step
    if billing and not physical:
        hyp, step = "Metering / billing artifact suspected - not evidence of physical loss", "meter_review"
        status = "Unusual pattern - data artifact suspected"
    elif physical:
        hyp = ("Suspected physical loss with concurrent demand increase (multi-cause)" if demand
               else "Suspected physical loss (leak)")
        step, status = "acoustic_verify", "Suspected loss - needs verification"
    elif verification_first:
        hyp, step = "Report-driven suspicion - not confirmed by meter or pressure data", "verify_reports"
        status = "Unusual pattern - needs verification"
    elif suspicion >= 0.15 and h is not None and h.details.get("event_score", 0) >= 0.3:
        hyp, step, status = "Pressure stress", "pressure_survey", "Unusual pattern - needs verification"
    elif suspicion >= 0.15:
        hyp, step, status = "Weak or mixed signals", "verify_reports", "Unusual pattern - needs verification"
    else:
        hyp, step, status = "No significant anomaly on current evidence", "monitor", "Monitor"
    step_text, crew_type = NEXT_STEPS[step]
    if degraded and step != "monitor":
        step_text = "Confirm readings manually (feed not live), then: " + step_text

    flagged = bool(conflicts) or degraded or bool(unavailable)
    # A "monitor" item has nothing to act on; it needs review only when something is wrong with the inputs.
    review = flagged if step == "monitor" else (cband != "high" or flagged)

    alternatives = [
        {"hypothesis": "Physical loss (leak / burst)",
         "assessment": "supported" if physical else "not supported" if t else "unknown (temporal role down)",
         "basis": f"night flow {td.get('night_flow_uplift_pct', 'n/a')}% vs baseline; CUSUM {td.get('cusum', 'n/a')}"},
        {"hypothesis": "Metering / billing artifact",
         "assessment": "supported" if billing else "not supported" if t else "unknown",
         "basis": "billing_batch flag or consumption up with inflow flat"},
        {"hypothesis": "Demand surge (e.g. heat)",
         "assessment": "supported" if demand else "not supported" if t else "unknown",
         "basis": f"consumption {td.get('consumption_change_pct', 'n/a')}%, inflow {td.get('inflow_change_pct', 'n/a')}%"},
        {"hypothesis": "Data / feed problem",
         "assessment": "supported" if degraded else "not indicated",
         "basis": f"pressure feed {feed}; metric flags {td.get('flags', [])}"},
        {"hypothesis": "Report repetition without a real fault",
         "assessment": ("possible" if r is not None and "possible_viral_repetition" in r.patterns else
                        "possible" if verification_first else "not indicated" if r is not None else "no reports"),
         "basis": (f"{r.details['raw_count']} raw / {r.details['unique_incidents']} unique, "
                   f"social share {r.details['social_share']:.0%}") if r is not None else "no reports in window"},
    ]

    factors = [
        {"name": ROLE_LABEL[k], "score": round(roles[k].score, 3) if roles.get(k) else None,
         "confidence": round(conf[k], 3) if k in conf else None, "weight": ROLE_WEIGHT[k],
         "contribution": round(ROLE_WEIGHT[k] * ev[k], 3), "available": roles.get(k) is not None}
        for k in ROLE_WEIGHT
    ]
    factors.append({"name": "Suspicion (noisy-OR of role evidence)", "value": round(suspicion, 3)})
    if imp is not None:
        for k, v in imp.details["factors"].items():
            factors.append({"name": f"Impact: {k.replace('_', ' ')}", "value": v, "weight": IMPACT_WEIGHTS[k],
                            "contribution": round(IMPACT_WEIGHTS[k] * v, 3)})
    factors.append({"name": "Impact multiplier (0.5 + 0.5 x impact)", "value": round(0.5 + 0.5 * impact, 3)})

    dma = store.get("dma_master", (dma_id,))
    return {
        "dma_id": dma_id,
        "dma_name": dma["name"],
        "zone_code": dma["zone_code"],
        "priority_score": round(priority, 1),
        "suspicion": round(suspicion, 3),
        "impact": round(impact, 3),
        "confidence": round(overall, 3),
        "confidence_band": cband,
        "review_required": review,
        "auto_dispatch": False,
        "mode": "degraded" if degraded else "normal",
        "status_label": status,
        "primary_hypothesis": hyp,
        "patterns": sorted({p for v in roles.values() if v for p in v.patterns}),
        "next_step": {"code": step, "text": step_text, "crew_type": crew_type},
        "factors": factors,
        "policy_rules_fired": rules,
        "conflicts": conflicts,
        "alternatives": alternatives,
        "human_decisions": human,
        "caveats": caveats + [c for v in roles.values() if v for c in v.caveats],
        "gaps": sorted(unavailable),
        "roles": {k: (v.to_dict() if v else None) for k, v in roles.items()},
        "data_freshness": {
            "data_clock": fmt_ts(as_of),
            "metrics_as_of": fmt_ts(t.data_as_of) if t and t.data_as_of else None,
            "pressure_feed_status": feed,
            "pressure_last_live_at": fmt_ts(h.details["last_live_at"]) if h and h.details.get("last_live_at") else None,
            "pressure_delay_min": h.details.get("delay_min") if h else None,
            "rank_basis_as_of": fmt_ts(rank_basis) if rank_basis else None,
        },
        "policy_version": POLICY_VERSION,
    }


def fallback_rank(store: DataStore, dma_id: str, as_of: datetime, raw_reports: int, reason: str) -> dict:
    """PDF section 10: 'Model service unavailable -> Fallback ranker + manual review flag'.

    Transparent rules only: SLA urgency 40, critical sites 30, raw report count 20, open WO priority 10.
    """
    wos = [w for w in store.table("work_orders").values()
           if w["dma_id"] == dma_id and w["status"] in ("open", "assigned", "in_progress", "escalated")]
    slas = [w["sla_hours_remaining"] for w in wos if w.get("sla_hours_remaining") is not None]
    sla = sla_factor(min(slas) if slas else None)
    sites = [s for s in store.table("critical_sites").values() if s["dma_id"] == dma_id]
    crit = clip(len(sites) / 2)
    rep = clip(raw_reports / 5)
    prio = max([{"high": 1.0, "medium": 0.6, "low": 0.3}.get(w.get("priority_hint") or "low", 0.3) for w in wos] or [0.0])
    score = 40 * sla + 30 * crit + 20 * rep + 10 * prio
    dma = store.get("dma_master", (dma_id,))
    return {
        "dma_id": dma_id, "dma_name": dma["name"], "zone_code": dma["zone_code"],
        "priority_score": round(score, 1), "suspicion": None, "impact": None,
        "confidence": None, "confidence_band": "unknown", "review_required": True, "auto_dispatch": False,
        "mode": "fallback", "status_label": "Fallback ranking - manual review required",
        "primary_hypothesis": "Not assessed (intelligence unavailable)", "patterns": [],
        "next_step": {"code": "manual_review", "text": "Manual review by coordinator; intelligence roles unavailable",
                      "crew_type": None},
        "factors": [
            {"name": "SLA urgency", "value": sla, "weight": 40, "contribution": round(40 * sla, 1)},
            {"name": "Critical sites in DMA", "value": len(sites), "weight": 30, "contribution": round(30 * crit, 1)},
            {"name": "Raw citizen reports (last 6 h, not deduplicated)", "value": raw_reports, "weight": 20,
             "contribution": round(20 * rep, 1)},
            {"name": "Highest open work-order priority", "value": prio, "weight": 10, "contribution": round(10 * prio, 1)},
        ],
        "policy_rules_fired": [{"rule": "F0 fallback_ranker", "detail": reason}],
        "conflicts": [], "alternatives": [],
        "human_decisions": ["Intelligence is unavailable: every item needs manual assessment before any dispatch."],
        "caveats": [f"Fallback ranker active: {reason}. Scores are rule-based ordering, not risk estimates."],
        "gaps": ["fusion"], "roles": {},
        "data_freshness": {"data_clock": fmt_ts(as_of)},
        "policy_version": "fallback-ranker-1.0",
    }
