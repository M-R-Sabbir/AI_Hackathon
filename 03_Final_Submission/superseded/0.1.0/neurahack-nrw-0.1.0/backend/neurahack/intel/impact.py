"""Role R4 - Impact ranker (PDF section 7: multi-criteria score with constraints).

Impact answers "if this suspicion is real, how much does it matter?" - independent of how likely
it is. Factors (weights are an engineering decision, documented in DECISIONS_AND_ASSUMPTIONS.md):
  critical sites in the DMA 0.35 | population served 0.25 | estimated excess loss 0.25 | SLA urgency 0.15
The crew-capacity constraint is applied after ranking by allocate_crews().
"""
from __future__ import annotations

from datetime import datetime

from ..ingest.store import DataStore
from .common import Evidence, RoleResult, clip, haversine_m

SITE_WEIGHT = {"hospital": 1.0, "clinic": 0.8, "school": 0.6, "other": 0.4}
WEIGHTS = {"critical_sites": 0.35, "population": 0.25, "excess_loss": 0.25, "sla_urgency": 0.15}
ACTIVE_WO = {"open", "assigned", "in_progress", "escalated"}


def sla_factor(hours: float | None) -> float:
    if hours is None:
        return 0.0
    if hours <= 24:
        return 1.0
    if hours <= 48:
        return 0.7
    if hours <= 72:
        return 0.5
    return 0.2


def analyze(store: DataStore, dma_id: str, as_of: datetime, temporal: RoleResult | None) -> RoleResult:
    dma = store.get("dma_master", (dma_id,))
    max_pop = max((d.get("population_est") or 0) for d in store.table("dma_master").values()) or 1
    ev, caveats = [], []

    sites = [s for s in store.table("critical_sites").values() if s["dma_id"] == dma_id]
    crit = clip(sum(SITE_WEIGHT.get(s["site_type"], 0.4) for s in sites))
    for s in sorted(sites, key=lambda s: -SITE_WEIGHT.get(s["site_type"], 0)):
        dist = haversine_m(s["lat"], s["lon"], dma["centroid_lat"], dma["centroid_lon"])
        ev.append(Evidence("Critical site", f"{s['site_type']}: {s['name']} (~{dist:.0f} m from DMA centroid)",
                           f"critical_sites {s['site_id']}", {"site_id": s["site_id"], "distance_m": round(dist)}))

    pop = dma.get("population_est")
    pop_f = (pop or 0) / max_pop
    ev.append(Evidence("Population served (estimate)", f"{pop:,}" if pop else "unknown", f"dma_master {dma_id}",
                       {"population_est": pop}))

    band = (temporal.details.get("loss_band_kl_day") if temporal else None)
    if temporal is None:
        loss_f = 0.0
        caveats.append("Temporal role unavailable: excess-loss estimate missing from impact.")
    elif band:
        loss_f = clip(((band[0] + band[1]) / 2) / 100)
        ev.append(Evidence("Excess loss band (from temporal role)", f"{band[0]}-{band[1]} kL/day", "temporal role",
                           {"low": band[0], "high": band[1]}))
    else:
        loss_f = 0.0

    slas = [w["sla_hours_remaining"] for w in store.table("work_orders").values()
            if w["dma_id"] == dma_id and w["status"] in ACTIVE_WO and w.get("sla_hours_remaining") is not None]
    min_sla = min(slas) if slas else None
    sla_f = sla_factor(min_sla)
    if min_sla is not None:
        ev.append(Evidence("Tightest open work-order SLA", f"{min_sla:g} h remaining (as supplied in work_orders.csv)",
                           "work_orders", {"sla_hours_remaining": min_sla}))

    factors = {"critical_sites": crit, "population": pop_f, "excess_loss": loss_f, "sla_urgency": sla_f}
    score = sum(WEIGHTS[k] * v for k, v in factors.items())
    return RoleResult("impact", dma_id, score, 0.8, [], ev, caveats,
                      details={"factors": {k: round(v, 3) for k, v in factors.items()}, "weights": WEIGHTS,
                               "critical_site_count": len(sites), "min_sla_hours": min_sla})
