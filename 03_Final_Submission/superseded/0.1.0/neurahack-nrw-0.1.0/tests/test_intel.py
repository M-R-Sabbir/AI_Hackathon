"""Intelligence roles, fusion policy and fallback: expected behaviour per PDF sections 7, 9, 10."""
import pytest

from neurahack.ingest import replay_scenarios
from neurahack.intel import Engine
from neurahack.intel.reports import classify, detect_language, normalize


@pytest.fixture(scope="module")
def snaps(baseline, data_dir):
    eng = Engine()
    out = {"base": eng.compute(baseline[0])}
    for ids in (["A"], ["B"], ["C"], ["D"], ["E"], ["B", "C"]):
        out["+".join(ids)] = eng.compute(replay_scenarios(data_dir, ids, baseline[0])[0])
    return out


def item(snap, dma):
    return next(i for i in snap["items"] if i["dma_id"] == dma)


def test_four_roles_run_and_all_affect_rank(snaps):
    s = snaps["base"]
    assert {k: v["status"] for k, v in s["role_health"].items()} == {
        "temporal": "ok", "hydraulic": "ok", "reports": "ok", "impact": "ok", "fusion": "ok"}
    gul = item(s, "DMA-GUL-014")
    contrib = {f["name"]: f.get("contribution") for f in gul["factors"]}
    assert contrib["Temporal / NRW anomaly"] > 0 and contrib["Hydraulic / stress"] > 0
    assert contrib["Citizen reports"] > 0 and gul["impact"] > 0


def test_ground_truth_never_reaches_ranking(baseline):
    store = baseline[0].copy()
    eng = Engine()
    before = [(i["dma_id"], i["priority_score"]) for i in eng.compute(store)["items"]]
    store.validation_labels = []  # labels live outside the records; dropping them changes nothing
    assert [(i["dma_id"], i["priority_score"]) for i in eng.compute(store)["items"]] == before


def test_baseline_leak_dmas_rank_top_with_night_flow_evidence(snaps):
    top2 = [i["dma_id"] for i in snaps["base"]["items"][:2]]
    assert set(top2) == {"DMA-GUL-014", "DMA-MDP-007"}
    gul = item(snaps["base"], "DMA-GUL-014")
    assert "night_flow_uplift" in gul["patterns"]
    assert gul["next_step"]["code"] == "acoustic_verify"
    assert gul["auto_dispatch"] is False


def test_scenario_a_billing_artifact_not_physical_loss(snaps):
    jtr = item(snaps["A"], "DMA-JTR-002")
    assert "billing_artifact_suspected" in jtr["patterns"]
    assert jtr["next_step"]["code"] == "meter_review"
    assert any(r["rule"].startswith("P3") for r in jtr["policy_rules_fired"])
    assert jtr["priority_score"] < 10 and jtr["review_required"]


def test_scenario_b_report_flood_is_verification_first(snaps):
    dhn = item(snaps["B"], "DMA-DHN-003")
    rep = dhn["roles"]["reports"]["details"]
    assert rep["raw_count"] == 10 and rep["unique_incidents"] < rep["raw_count"]
    assert dhn["next_step"]["code"] == "verify_reports"
    assert any(c["rule"].startswith("P4") for c in dhn["conflicts"])
    assert dhn["confidence"] <= 0.5 and dhn["review_required"]
    # report volume alone must not outrank the DMAs with physical evidence
    assert dhn["rank"] > 2


def test_scenario_c_stale_and_offline_are_degraded_without_high_certainty(snaps):
    s = snaps["C"]
    assert s["mode"] == "degraded" and set(s["degraded_dmas"]) == {"DMA-GUL-014", "DMA-MDP-007"}
    gul, mdp, dhn = item(s, "DMA-GUL-014"), item(s, "DMA-MDP-007"), item(s, "DMA-DHN-003")
    assert gul["confidence"] <= 0.45 and mdp["confidence"] <= 0.35
    assert gul["confidence_band"] != "high" and mdp["confidence_band"] == "low"
    assert gul["review_required"] and mdp["review_required"]
    assert gul["data_freshness"]["pressure_last_live_at"] == "2025-12-01T14:32:00Z"
    assert gul["data_freshness"]["metrics_as_of"] == "2025-12-01T00:00:00Z"
    assert dhn["mode"] == "normal"  # DMA-DHN-003 feed is live
    assert any("not current measurements" in c for c in gul["caveats"])


def test_scenario_d_multi_cause(snaps):
    mdp = item(snaps["D"], "DMA-MDP-007")
    assert {"night_flow_uplift", "demand_increase"} <= set(mdp["patterns"])
    assert any(c["rule"].startswith("P5") for c in mdp["conflicts"])
    assert "multi-cause" in mdp["primary_hypothesis"]


def test_scenario_e_rank_refresh_after_repair(snaps):
    before, after = item(snaps["base"], "DMA-GUL-014"), item(snaps["E"], "DMA-GUL-014")
    assert after["priority_score"] < before["priority_score"] / 2
    assert "night_flow_uplift" not in after["patterns"]


def test_b_and_c_together_on_same_baseline(snaps):
    s = snaps["B+C"]
    assert item(s, "DMA-DHN-003")["next_step"]["code"] == "verify_reports"
    assert item(s, "DMA-GUL-014")["mode"] == "degraded"


def test_crew_limit_respected(snaps):
    plan = snaps["base"]["crew_plan"]
    n1 = [p for p in plan if p["crew_id"] == "CREW-N1"]
    assert len(n1) <= 2  # CREW-N1 max_jobs_per_shift = 2
    assert all(p["crew_id"] != "CREW-N2" for p in plan)  # busy


def test_role_down_fuses_remaining_and_surfaces_gap(baseline):
    eng = Engine()
    eng.disabled_roles.add("reports")
    s = eng.compute(baseline[0])
    gul = item(s, "DMA-GUL-014")
    assert s["role_health"]["reports"]["status"] == "disabled"
    assert gul["gaps"] == ["reports"] and gul["review_required"]
    assert any(r["rule"].startswith("P1") for r in gul["policy_rules_fired"])


def test_role_exception_is_isolated(baseline):
    eng = Engine()

    def boom():
        raise RuntimeError("injected")

    eng.fault_injection["temporal"] = boom
    s = eng.compute(baseline[0])
    assert s["role_health"]["temporal"]["status"] == "error" and s["mode"] != "fallback"
    assert all("temporal" in i["gaps"] for i in s["items"])


def test_fallback_ranker_when_fusion_unavailable(baseline):
    eng = Engine()
    eng.fusion_available = False
    s = eng.compute(baseline[0])
    assert s["mode"] == "fallback"
    assert all(i["review_required"] and i["confidence"] is None and not i["auto_dispatch"] for i in s["items"])
    assert s["items"][0]["policy_rules_fired"][0]["rule"].startswith("F0")


def test_explanations_cite_evidence_and_bangla(snaps):
    gul = item(snaps["C"], "DMA-GUL-014")
    assert "+18" in gul["explanation"]["en"] and "PRIORITY CASE: DMA-GUL-014" in gul["explanation"]["en"]
    assert "মিনিট দেরি" in gul["explanation"]["bn"] and "সন্দেহজনক ক্ষতি" in gul["explanation"]["bn"]


def test_safe_wording(snaps):
    for s in snaps.values():
        for i in s["items"]:
            text = (i["explanation"]["en"] + i["status_label"] + i["primary_hypothesis"]).lower()
            for banned in ("theft", "illegal", "fraud", "confirmed leak", "proven"):
                assert banned not in text


def test_report_nlp_helpers():
    assert normalize("ধানমন্ডি ২৭-এ পানি নেই") == "ধানমন্ডি 27 এ পানি নেই"
    assert detect_language("Mirpur 10 e shower e pani kom") == "banglish"
    assert detect_language("বেড়িবাধে পানি আসে না") == "bn"
    assert "waterlogging" not in classify(normalize("ধানমন্ডি ২৭ জলাবদ্ধতা না পানি নেই"))
    assert "no_water" in classify(normalize("WASA line dry Dhanmondi 27"))


def test_reports_without_hint_mapped_by_gazetteer(snaps):
    by_id = {r["report_id"]: r for r in snaps["B"]["reports"]}
    for rid in ("RPT-B-0005", "RPT-B-0007", "RPT-B-0009"):
        assert by_id[rid]["dma_id"] == "DMA-DHN-003" and by_id[rid]["mapping_method"] == "gazetteer"
    assert by_id["RPT-1010"]["language_label_mismatch"]  # Banglish labelled en
