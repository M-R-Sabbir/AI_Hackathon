"""Role R1 - Temporal / NRW anomaly (PDF section 7: baseline, CUSUM, night-flow).

Per DMA, compares the latest observation to that DMA's own baseline (PDF section 12: "measure
change against each DMA's own baseline"):
  * baseline window = 28 days ending 7 days before the latest observation day, excluding rows
    flagged billing_batch / stale / estimated / interpolated;
  * robust z-scores (median / MAD) for night flow and apparent loss (inflow - metered consumption);
  * one-sided CUSUM of standardised night flow over the last 7 days for sustained drift;
  * pattern rules from the Data_Pack README: billing artifact = consumption up, inflow flat,
    apparent loss negative; demand surge = consumption and inflow up together, night flow flat;
    physical-loss pattern = night flow and apparent loss up.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..ingest.store import DataStore
from ..ingest.timeutil import fmt_ts
from .common import Evidence, RoleResult, clip, mad, median, pct

BASELINE_DAYS = 28
GAP_DAYS = 7
MIN_BASELINE = 14
EXCLUDE_FLAGS = {"billing_batch", "stale", "estimated", "interpolated"}
CUSUM_K, CUSUM_H = 0.5, 5.0


def _flags(store: DataStore, dma_id: str, row: dict) -> list[str]:
    eff = store.effective_metric_state(dma_id)
    if eff and eff["values_observed_at"] == row["ts"]:
        return list(eff["data_quality_flags"])
    return list(row.get("data_quality_flags", []))


def analyze(store: DataStore, dma_id: str, as_of: datetime) -> RoleResult:
    rows = sorted((r for (d, ts), r in store.table("dma_metrics").items() if d == dma_id and ts <= as_of),
                  key=lambda r: r["ts"])
    if not rows:
        return RoleResult("temporal", dma_id, 0.0, 0.1, status="insufficient_data",
                          caveats=["No metric observations for this DMA."])
    latest = rows[-1]
    flags = _flags(store, dma_id, latest)
    lineage = store.lineage.get("dma_metrics", {})
    ref_day = latest["ts"].replace(hour=0, minute=0, second=0, microsecond=0)
    daily = [r for r in rows if r["ts"].hour == 0 and r["ts"].minute == 0]
    lo, hi = ref_day - timedelta(days=GAP_DAYS + BASELINE_DAYS), ref_day - timedelta(days=GAP_DAYS)
    base = [r for r in daily if lo <= r["ts"] < hi and not set(r.get("data_quality_flags", [])) & EXCLUDE_FLAGS]
    short_baseline = len(base) < MIN_BASELINE
    if short_baseline:  # fall back to every clean earlier day
        base = [r for r in daily if r["ts"] < ref_day and not set(r.get("data_quality_flags", [])) & EXCLUDE_FLAGS]
    if len(base) < 3:
        return RoleResult("temporal", dma_id, 0.0, 0.15, status="insufficient_data", data_as_of=latest["ts"],
                          caveats=[f"Only {len(base)} clean baseline day(s); cannot assess change."])
    gen_share = sum(1 for r in base if lineage.get((dma_id, r["ts"]), {}).get("origin") == "generated") / len(base)

    nf_vals = [r["night_flow_kl_h"] for r in base]
    nf_med = median(nf_vals)
    nf_scale = max(1.4826 * mad(nf_vals), 0.02 * nf_med, 0.05)
    nf = latest["night_flow_kl_h"]
    nf_z = (nf - nf_med) / nf_scale
    nf_up = nf / nf_med - 1 if nf_med else 0.0

    cons_med = median([r["metered_consumption_kl"] for r in base])
    cons = latest["metered_consumption_kl"]
    cons_chg = cons / cons_med - 1 if cons_med else 0.0
    with_inflow = [r for r in base if r.get("inflow_kl") is not None]
    inflow = latest.get("inflow_kl")
    al_latest = al_med = al_scale = al_z = al_excess = infl_chg = None
    if with_inflow and inflow is not None:
        al_vals = [r["inflow_kl"] - r["metered_consumption_kl"] for r in with_inflow]
        al_med = median(al_vals)
        al_scale = max(1.4826 * mad(al_vals), 0.05 * abs(al_med), 1.0)
        al_latest = inflow - cons
        al_excess = al_latest - al_med
        al_z = al_excess / al_scale
        infl_med = median([r["inflow_kl"] for r in with_inflow])
        infl_chg = inflow / infl_med - 1 if infl_med else 0.0

    # CUSUM over the evaluation window (days after the baseline window).
    s = 0.0
    trail = 0
    for r in [r for r in daily if r["ts"] >= hi] or [latest]:
        z = (r["night_flow_kl_h"] - nf_med) / nf_scale
        s = max(0.0, s + z - CUSUM_K)
        trail = trail + 1 if z > 1 else 0
    cusum_alarm = s >= CUSUM_H

    billing = ("billing_batch" in flags
               or (al_latest is not None and al_latest < 0)
               or (infl_chg is not None and cons_chg >= 0.10 and abs(infl_chg) < 0.03))
    nf_uplift = nf_z >= 3 and nf_up >= 0.08
    al_widen = al_z is not None and al_z >= 3 and al_excess > 0 and not billing
    demand = infl_chg is not None and cons_chg >= 0.05 and infl_chg >= 0.05 and not billing

    comp_nf = clip((nf_up - 0.03) / 0.20) if nf_z >= 2 else 0.0
    comp_al = clip((al_excess / max(abs(al_med), 10.0) - 0.1) / 1.0) if (al_z or 0) >= 2 and not billing else 0.0
    score = 0.7 * max(comp_nf, comp_al) + 0.3 * min(comp_nf, comp_al)

    patterns = []
    if nf_uplift:
        patterns.append("night_flow_uplift")
    if al_widen:
        patterns.append("apparent_loss_widening")
    if cusum_alarm and nf_z >= 3:  # sustained AND still elevated now (not just past drift)
        patterns.append("sustained_night_flow_drift")
    if billing:
        patterns.append("billing_artifact_suspected")
    if demand:
        patterns.append("demand_increase")

    src = f"dma_metrics {fmt_ts(latest['ts'])}"
    base_desc = f"{len(base)}-day baseline median"
    ev = [
        Evidence("Night flow vs baseline", f"{pct(nf_up)} ({nf} vs {nf_med:.2f} kL/h, z={nf_z:.1f})", src,
                 {"night_flow_kl_h": nf, "baseline_median": round(nf_med, 3), "robust_z": round(nf_z, 2),
                  "baseline_days": len(base)}),
        Evidence("Metered consumption vs baseline", f"{pct(cons_chg)} ({cons} vs {cons_med:.1f} kL/day)", src,
                 {"metered_consumption_kl": cons, "baseline_median": round(cons_med, 1)}),
    ]
    if al_latest is not None:
        ev.append(Evidence("Apparent loss (inflow - metered)",
                           f"{al_latest:.1f} kL/day vs {base_desc} {al_med:.1f} (z={al_z:.1f})", src,
                           {"inflow_kl": inflow, "apparent_loss_kl": round(al_latest, 1),
                            "baseline_median": round(al_med, 1), "robust_z": round(al_z, 2)}))
        ev.append(Evidence("Inflow vs baseline", pct(infl_chg), src, {"inflow_kl": inflow}))
    ev.append(Evidence("Night-flow CUSUM (7-day window)", f"{s:.1f} (alarm at {CUSUM_H}); {trail} day(s) above +1 sigma",
                       "dma_metrics", {"cusum": round(s, 2), "days_above_1sigma": trail}))
    ev.append(Evidence("Data quality flags on latest values", ", ".join(flags) or "none", src, {"flags": flags}))

    loss_band = None
    if al_excess is not None and al_excess > 0 and not billing:
        half = 1.96 * al_scale
        loss_band = (round(max(0.0, al_excess - half), 1), round(al_excess + half, 1))
        ev.append(Evidence("Estimated excess loss band", f"{loss_band[0]}-{loss_band[1]} kL/day",
                           "derived: apparent loss - baseline median +/- 1.96 x robust scale",
                           {"low": loss_band[0], "high": loss_band[1]}))

    caveats = []
    conf = 0.85
    if gen_share > 0.5:
        conf = min(conf, 0.75)
        caveats.append(f"Baseline is {gen_share:.0%} generated history (labelled synthetic; see DATA_NOTE).")
    if short_baseline:
        conf *= 0.6
        caveats.append(f"Short baseline ({len(base)} days).")
    if set(flags) & {"stale", "estimated"}:
        conf *= 0.5
        caveats.append(f"Latest metric values flagged {'/'.join(sorted(set(flags) & {'stale', 'estimated'}))}; "
                       f"values last observed {fmt_ts(latest['ts'])}.")
    if billing:
        conf *= 0.7
        caveats.append("Billing-batch signature: metered consumption moved without inflow; apparent loss is not "
                       "a reliable physical-loss indicator for this row.")
    age_h = (as_of - latest["ts"]).total_seconds() / 3600
    if age_h > 36:
        conf *= 0.7
        caveats.append(f"Latest metrics are {age_h:.0f} h old.")

    return RoleResult(
        "temporal", dma_id, score, conf, patterns, ev, caveats, data_as_of=latest["ts"],
        details={"night_flow_uplift_pct": round(nf_up * 100, 1), "night_flow_z": round(nf_z, 2),
                 "consumption_change_pct": round(cons_chg * 100, 1),
                 "inflow_change_pct": round(infl_chg * 100, 1) if infl_chg is not None else None,
                 "apparent_loss_excess_kl": round(al_excess, 1) if al_excess is not None else None,
                 "loss_band_kl_day": loss_band, "cusum": round(s, 2), "baseline_days": len(base),
                 "baseline_generated_share": round(gen_share, 2), "flags": flags,
                 "billing_artifact": billing, "demand_increase": demand, "physical_pattern": nf_uplift or al_widen},
    )
