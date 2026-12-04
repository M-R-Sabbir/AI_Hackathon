"""Explanation role (optional in PDF section 7): fixed templates bound to stored evidence fields.

No language model is used, so no reading can be invented (PDF section 7: "do not invent
readings"; section 15: text must cite evidence fields). Every number below comes from the fused
item or its role outputs. Wording follows section 15: "suspected loss", "needs verification".
"""
from __future__ import annotations

from ..ingest.store import DataStore

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
BN_CONF = {"high": "উচ্চ", "medium": "মাঝারি", "low": "কম", "unknown": "অনির্ধারিত"}
BN_STEP = {
    "acoustic_verify": "শব্দ শনাক্তকারী যন্ত্র দিয়ে পাইপে লিক আছে কি না যাচাই করতে মাঠে দল পাঠানো (খননের আগে যাচাই)",
    "meter_review": "মিটার ও বিলিং তথ্য পর্যালোচনা; এখনই মাঠে দল পাঠানোর প্রয়োজন নেই",
    "verify_reports": "মেরামত দল পাঠানোর আগে অভিযোগগুলো যাচাই করা (ফোনে বা সরেজমিনে)",
    "pressure_survey": "চাপ জরিপ দল দিয়ে পানির চাপ যাচাই করা",
    "monitor": "পর্যবেক্ষণ চালিয়ে যাওয়া; এখনই দল পাঠানোর প্রয়োজন নেই",
    "manual_review": "সমন্বয়কারীর হাতে পর্যালোচনা; স্বয়ংক্রিয় বিশ্লেষণ এখন বন্ধ",
}


def bn(x: object) -> str:
    return str(x).translate(BN_DIGITS)


def _bangla_area(store: DataStore, dma_id: str, fallback: str) -> str:
    for lm in sorted(store.table("landmark_gazetteer").values(), key=lambda lm: lm["landmark_id"]):
        if lm["dma_id"] == dma_id:
            for alias in lm["aliases"].split("|"):
                if any("ঀ" <= ch <= "৿" for ch in alias):
                    return alias
    return fallback


def explain(item: dict, rank: int, store: DataStore) -> dict:
    roles = item.get("roles") or {}
    t, h, r = roles.get("temporal"), roles.get("hydraulic"), roles.get("reports")
    fresh = item.get("data_freshness", {})
    en_evidence, bn_lines = [], []
    area = _bangla_area(store, item["dma_id"], item["dma_name"])

    if r:
        d = r["details"]
        en_evidence.append(f"{d['raw_count']} reports in 6h ({d['unique_incidents']} unique)")
        bn_lines.append(f"{area} এলাকায় গত ৬ ঘণ্টায় {bn(d['raw_count'])}টি অভিযোগ এসেছে "
                        f"(স্বতন্ত্র ঘটনা {bn(d['unique_incidents'])}টি)।")
    if t and t.get("details"):
        d = t["details"]
        en_evidence.append(f"night flow {d['night_flow_uplift_pct']:+.1f}% vs {d['baseline_days']}d baseline")
        if d["night_flow_uplift_pct"] >= 3:
            bn_lines.append(f"{item['dma_id']} এলাকায় রাতে পানির প্রবাহ স্বাভাবিকের চেয়ে "
                            f"{bn(round(d['night_flow_uplift_pct']))}% বেশি।")
        if d.get("billing_artifact"):
            bn_lines.append("বিলিং ব্যাচের কারণে মিটারকৃত ব্যবহার বেড়েছে কিন্তু সরবরাহ বাড়েনি — "
                            "এটি সম্ভবত তথ্যগত ত্রুটি, পানির প্রকৃত ক্ষতি নয়।")
        if d.get("loss_band_kl_day"):
            lo, hi = d["loss_band_kl_day"]
            en_evidence.append(f"excess loss band {lo}-{hi} kL/day")
    for e in (h or {}).get("evidence", []):
        if e["label"] == "Open work order":
            en_evidence.append(e["value"])
    if fresh.get("pressure_feed_status") == "stale":
        bn_lines.append(f"পানির চাপ মাপার সেন্সর থেকে তথ্য আসতে {bn(fresh.get('pressure_delay_min'))} মিনিট দেরি হচ্ছে।")
    elif fresh.get("pressure_feed_status") == "offline":
        bn_lines.append("পানির চাপ মাপার সেন্সর বন্ধ (অফলাইন); সর্বশেষ জানা তথ্য ব্যবহার করা হচ্ছে।")
    if any(c["rule"].startswith("P4") for c in item.get("conflicts", [])):
        bn_lines.append("অভিযোগ বেড়েছে কিন্তু মিটার ও চাপের তথ্যে কোনো পরিবর্তন নেই — তাই আগে যাচাই প্রয়োজন।")
    bn_lines.append(f"তাই এই মূল্যায়নের ওপর আস্থা {BN_CONF[item['confidence_band']]}।")
    bn_lines.append(f"পরবর্তী নিরাপদ পদক্ষেপ: {BN_STEP.get(item['next_step']['code'], item['next_step']['text'])}।")
    bn_lines.append("এটি সন্দেহজনক ক্ষতি — যাচাই প্রয়োজন; চূড়ান্ত সিদ্ধান্ত অপারেটরের।")

    impact_bits = []
    if t and t.get("details", {}).get("loss_band_kl_day"):
        lo, hi = t["details"]["loss_band_kl_day"]
        impact_bits.append(f"NRW band {lo}-{hi} kL/day")
    imp = roles.get("impact")
    for e in (imp or {}).get("evidence", []):
        if e["label"] == "Critical site":
            impact_bits.append(e["value"])
    caveat = " | ".join(c.rstrip(".") for c in item.get("caveats", [])[:2]) or "none"
    conf_txt = f"{item['confidence']:.2f} ({item['confidence_band']})" if item.get("confidence") is not None else "unknown"
    en = "\n".join([
        f"PRIORITY CASE: {item['dma_id']} | Rank #{rank} | {item['status_label']}",
        f"Pattern: {', '.join(item['patterns']) or item['primary_hypothesis']}",
        f"Evidence: {'; '.join(en_evidence) or 'no anomaly indicators'}",
        f"Impact: {'; '.join(impact_bits) or 'no critical sites / loss estimate'}",
        f"Next step: {item['next_step']['text']}",
        f"Confidence: {conf_txt}; review required: {'yes' if item['review_required'] else 'no'}",
        f"Caveat: {caveat}",
    ])
    return {"en": en, "bn": " ".join(bn_lines), "generator": "template-1.0 (evidence-bound, no LLM)"}
