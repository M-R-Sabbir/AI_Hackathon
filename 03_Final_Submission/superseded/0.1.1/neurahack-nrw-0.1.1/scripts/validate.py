"""Offline validation harness (PDF section 13, deliverable 4: "validation approach").

ground_truth_tag values are kept out of every record the ranking reads (they live in
store.validation_labels). This script is the ONLY consumer: it compares what the roles and the
fusion policy concluded with those offline labels, and checks the expected scenario behaviours
in PDF section 9. It reports exactly what it measured; with 10 labelled rows it is a sanity
check, not a statistical accuracy estimate.

Checks:
  1. Label check: for every labelled metric row (baseline, scenarios A/D, holdout), run the
     temporal role point-in-time (as_of = row ts) and compare its pattern call with the tag.
  2. Scenario check: replay A-E and B+C and compare the fused queue with the expected behaviour.
  3. Leakage check: dropping all labels leaves the ranking unchanged.

Usage: python scripts/validate.py [--out docs/evidence/validation_report.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from neurahack.ingest import load_baseline, load_holdout, replay_scenarios
from neurahack.ingest.config import default_data_dir
from neurahack.ingest.timeutil import fmt_ts
from neurahack.intel import Engine
from neurahack.intel import temporal

LOSS = {"night_flow_uplift", "sustained_night_flow_drift"}

# Expected temporal call per tag (team's reading of PDF sections 9 and 12).
EXPECT = {
    "physical_leak_onset": ("loss pattern present", lambda p: bool(LOSS & p)),
    "billing_batch_artifact": ("billing artifact flagged, no loss pattern",
                               lambda p: "billing_artifact_suspected" in p and not (LOSS & p)),
    "heat_demand_surge": ("demand increase flagged", lambda p: "demand_increase" in p),
    "ok": ("no loss pattern (negative control)", lambda p: not (LOSS & p)),
}


def label_rows(store) -> list[dict]:
    return [{"dma_id": l["key"][0], "ts": l["key"][1], "tag": l["value"], "source": l["source_file"],
             "row": l["source_row"], "origin": l["origin"]}
            for l in store.validation_labels if l["table"] == "dma_metrics" and l["field"] == "ground_truth_tag"]


def check_labels(stores: list[tuple[str, object]]) -> list[dict]:
    out, seen = [], set()
    for ctx, store in stores:
        for lab in label_rows(store):
            k = (lab["dma_id"], lab["ts"], lab["tag"])
            if k in seen:
                continue
            seen.add(k)
            res = temporal.analyze(store, lab["dma_id"], lab["ts"])
            pats = set(res.patterns)
            desc, fn = EXPECT.get(lab["tag"], ("(no expectation defined)", lambda p: None))
            out.append({
                "context": ctx, "dma_id": lab["dma_id"], "ts": fmt_ts(lab["ts"]), "tag": lab["tag"],
                "source": f'{lab["source"]}:{lab["row"]}', "expected": desc, "temporal_patterns": sorted(pats),
                "temporal_score": res.score, "temporal_confidence": res.confidence, "pass": fn(pats),
            })
    return out


def item(snap, dma):
    return next(i for i in snap["items"] if i["dma_id"] == dma)


def check_scenarios(data_dir, base) -> list[dict]:
    eng = Engine()
    s0 = eng.compute(base)
    snaps = {k: eng.compute(replay_scenarios(data_dir, list(k), base)[0]) for k in ("A", "B", "C", "D", "E", "BC")}
    rules = lambda it: {r["rule"].split()[0] for r in it["policy_rules_fired"]} | {c["rule"].split()[0] for c in it["conflicts"]}
    checks = []

    def add(sid, expectation, ok, observed):
        checks.append({"scenario": sid, "expectation": expectation, "pass": bool(ok), "observed": observed})

    a = item(snaps["A"], "DMA-JTR-002")
    add("A", "Billing spike treated as artifact, not physical loss; confidence adjusted",
        "billing_artifact_suspected" in a["patterns"] and a["next_step"]["code"] == "meter_review" and a["review_required"],
        {"patterns": a["patterns"], "next_step": a["next_step"]["code"], "confidence": a["confidence"],
         "priority": a["priority_score"], "rules": sorted(rules(a))})
    b = item(snaps["B"], "DMA-DHN-003")
    rep = b["roles"]["reports"]["details"]
    add("B", "Report-driven suspicion; verification-first; dedup; no over-certainty",
        b["next_step"]["code"] == "verify_reports" and rep["unique_incidents"] < rep["raw_count"]
        and b["confidence"] <= 0.5 and b["review_required"],
        {"raw_reports": rep["raw_count"], "unique_incidents": rep["unique_incidents"], "rank": b["rank"],
         "confidence": b["confidence"], "next_step": b["next_step"]["code"], "rules": sorted(rules(b))})
    c = snaps["C"]
    cg, cm = item(c, "DMA-GUL-014"), item(c, "DMA-MDP-007")
    add("C", "Degraded mode per DMA; timestamps shown; no false high certainty",
        set(c["degraded_dmas"]) == {"DMA-GUL-014", "DMA-MDP-007"} and cg["confidence_band"] != "high"
        and cm["confidence_band"] != "high" and cg["data_freshness"]["pressure_last_live_at"] is not None
        and item(c, "DMA-DHN-003")["mode"] == "normal",
        {"degraded": c["degraded_dmas"], "GUL-014": [cg["confidence"], cg["confidence_band"]],
         "MDP-007": [cm["confidence"], cm["confidence_band"]], "GUL-014 last live": cg["data_freshness"]["pressure_last_live_at"]})
    d = item(snaps["D"], "DMA-MDP-007")
    add("D", "Multi-cause narrative (heat demand + real leak)",
        {"night_flow_uplift", "demand_increase"} <= set(d["patterns"]) and "P5" in rules(d),
        {"patterns": d["patterns"], "hypothesis": d["primary_hypothesis"], "rules": sorted(rules(d))})
    e0, e1 = item(s0, "DMA-GUL-014"), item(snaps["E"], "DMA-GUL-014")
    add("E", "Rank refresh after work order closure and normalised metrics (case closure: see tests/test_api.py)",
        e1["priority_score"] < e0["priority_score"] and "night_flow_uplift" not in e1["patterns"],
        {"priority_before": e0["priority_score"], "priority_after": e1["priority_score"],
         "rank_before": e0["rank"], "rank_after": e1["rank"]})
    bc = snaps["BC"]
    add("B+C", "B and C together on the same baseline",
        item(bc, "DMA-DHN-003")["next_step"]["code"] == "verify_reports" and item(bc, "DMA-GUL-014")["mode"] == "degraded",
        {"mode": bc["mode"], "top3": [(i["dma_id"], i["priority_score"], i["confidence"]) for i in bc["items"][:3]]})
    top2 = {i["dma_id"] for i in s0["items"][:2]}
    add("baseline", "DMAs with physical-loss labels in the starter data rank at the top",
        top2 == {"DMA-GUL-014", "DMA-MDP-007"},
        {"top3": [(i["dma_id"], i["priority_score"], i["next_step"]["code"]) for i in s0["items"][:3]]})
    return checks


def leakage_check(base) -> dict:
    eng = Engine()
    before = [(i["dma_id"], i["priority_score"], i["confidence"]) for i in eng.compute(base)["items"]]
    s = base.copy()
    s.validation_labels = []
    after = [(i["dma_id"], i["priority_score"], i["confidence"]) for i in eng.compute(s)["items"]]
    return {"labels_removed": len(base.validation_labels), "ranking_identical": before == after}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    data_dir = default_data_dir()
    base, _ = load_baseline(data_dir)
    hold, _ = load_holdout(data_dir, base)
    stores = [("baseline", base), ("holdout", hold)]
    for sid in ("A", "D"):
        stores.append((f"scenario {sid}", replay_scenarios(data_dir, [sid], base)[0]))
    labels = check_labels(stores)
    scen = check_scenarios(data_dir, base)
    leak = leakage_check(base)
    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Offline validation. Labels are never read by ranking. Small label set: sanity check only, "
                "not an accuracy estimate. Baseline history is generated (see DATA_NOTE.md), which limits "
                "what these checks can show.",
        "label_checks": labels,
        "label_summary": {"total": len(labels), "pass": sum(1 for l in labels if l["pass"]),
                          "fail": sum(1 for l in labels if l["pass"] is False)},
        "scenario_checks": scen,
        "scenario_summary": {"total": len(scen), "pass": sum(1 for s in scen if s["pass"])},
        "leakage_check": leak,
    }
    for l in labels:
        print(f'[{"PASS" if l["pass"] else "FAIL"}] label {l["tag"]:<24} {l["dma_id"]} {l["ts"]} ({l["context"]}) '
              f'-> {l["temporal_patterns"]}')
    for s in scen:
        print(f'[{"PASS" if s["pass"] else "FAIL"}] scenario {s["scenario"]:<8} {s["expectation"]}')
    print(f'[{"PASS" if leak["ranking_identical"] else "FAIL"}] leakage: ranking identical without labels')
    if a.out:
        with open(a.out, "w") as f:
            json.dump(report, f, indent=2, default=str)
        print(f"wrote {a.out}")
    ok = report["label_summary"]["fail"] == 0 and report["scenario_summary"]["pass"] == len(scen) and leak["ranking_identical"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
