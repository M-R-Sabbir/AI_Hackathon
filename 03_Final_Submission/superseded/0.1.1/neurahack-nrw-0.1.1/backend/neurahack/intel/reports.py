"""Role R3 - Citizen reports (PDF section 7: dedup, cluster, landmark->DMA; TF-IDF / small text models).

Steps, all deterministic:
  1. Normalise text (NFC, lower-case, Bangla digits -> ASCII, punctuation -> space).
  2. Detect script/language; flag label mismatches (PDF section 12: labels are not always right).
  3. Map to a DMA: valid dma_id_hint > gazetteer alias in landmark/text > point-in-polygon.
     No match, or matches to several DMAs, -> needs_review (README: "flag for review rather than guessed").
  4. Classify the complaint with a small BN/EN/Banglish lexicon.
  5. Cluster duplicates per DMA: explicit duplicate_of + character TF-IDF cosine >= 0.75 within 2 h.
  6. Per DMA, over the last 6 h: raw vs unique incidents, channel mix, viral share -> signal and confidence.
     Report volume alone is never treated as proof (confidence is capped at 0.8 and cut for duplication/viral share).
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..ingest.store import DataStore
from ..ingest.timeutil import fmt_ts
from .common import REPORT_WINDOW_HOURS, Evidence, RoleResult, clip

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
PUNCT = re.compile(r"[!\"#$%&'()*+,./:;<=>?@\[\\\]^`{|}~।॥_-]")
BANGLA = re.compile(r"[ঀ-৿]")
LATIN = re.compile(r"[a-z]")
BANGLISH_TOKENS = {"pani", "kom", "nai", "nei", "e", "matro", "ase", "ashe", "na", "jol", "chap", "khub", "bondho"}
CHANNEL_WEIGHT = {"call_center": 0.9, "app": 0.8, "ward_booth": 0.8, "social": 0.5}
SIM_THRESHOLD = 0.75
DEDUP_WINDOW = timedelta(hours=2)

# Complaint lexicon (BN / EN / Banglish). Order = precedence when several match.
LEXICON = [
    ("leak_visible", ["leak", "লিক", "ফেটে", "fete", "burst", "পাইপ ফাটা"]),
    ("no_water", ["পানি নেই", "পানি আসে না", "no water", "pani nai", "pani nei", "dry", "পানি নাই"]),
    ("low_pressure", ["চাপ", "low pressure", "pressure", "pani kom", "trickle", "কম"]),
    ("waterlogging", ["জলাবদ্ধতা", "waterlogging", "jolabaddhota"]),
]


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").lower().translate(BN_DIGITS)
    t = PUNCT.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def detect_language(text: str) -> str:
    bn = len(BANGLA.findall(text))
    lat = len(LATIN.findall(text.lower()))
    if bn and lat:
        return "mixed"
    if bn:
        return "bn"
    tokens = set(normalize(text).split())
    return "banglish" if tokens & BANGLISH_TOKENS else "en"


def classify(norm_text: str) -> list[str]:
    found = [label for label, words in LEXICON if any(normalize(w) in norm_text for w in words)]
    # "জলাবদ্ধতা না পানি নেই" = "not waterlogging, no water": negated waterlogging is not a waterlogging report.
    if "waterlogging" in found and re.search(r"জলাবদ্ধতা\s+না", norm_text):
        found.remove("waterlogging")
    return found or ["unclassified"]


class Gazetteer:
    def __init__(self, store: DataStore):
        self.entries = []
        for lm in store.table("landmark_gazetteer").values():
            for alias in {lm["landmark"], *lm["aliases"].split("|")}:
                a = normalize(alias)
                if a:
                    self.entries.append((a, lm["dma_id"], lm["landmark_id"]))
        self.entries.sort(key=lambda e: -len(e[0]))

    def match(self, text: str) -> list[tuple[str, str, str]]:
        hits = []
        for alias, dma, lm_id in self.entries:
            if LATIN.search(alias):
                if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", text):
                    hits.append((alias, dma, lm_id))
            elif alias in text:
                hits.append((alias, dma, lm_id))
        return hits


def _point_in_polygon(lon: float, lat: float, ring: list) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def map_report(r: dict, store: DataStore, gaz: Gazetteer) -> dict:
    norm = normalize(r["text"])
    lang = detect_language(r["text"])
    dma_ids = store.dma_ids()
    hits = gaz.match(normalize(r.get("landmark") or "")) + gaz.match(norm)
    gaz_dmas = sorted({h[1] for h in hits})
    out = {"report_id": r["report_id"], "ts": r["ts"], "channel": r["channel"], "text": r["text"],
           "normalized_text": norm, "language_label": r["language"], "language_detected": lang,
           # Banglish (Bangla in Latin script) maps to the schema's "mixed" label.
           "language_label_mismatch": {"banglish": "mixed"}.get(lang, lang) != r["language"],
           "complaint_types": classify(norm), "gazetteer_matches": sorted({h[2] for h in hits}),
           "duplicate_of": r.get("duplicate_of"), "dma_id": None, "mapping_method": None,
           "mapping_confidence": 0.0, "needs_review": False, "review_reason": None}
    hint = r.get("dma_id_hint")
    if hint in dma_ids:
        out.update(dma_id=hint, mapping_method="dma_id_hint", mapping_confidence=0.9)
        if gaz_dmas and hint not in gaz_dmas:
            out.update(needs_review=True, mapping_confidence=0.5,
                       review_reason=f"dma_id_hint {hint} disagrees with landmark/text match {gaz_dmas}")
    elif len(gaz_dmas) == 1:
        out.update(dma_id=gaz_dmas[0], mapping_method="gazetteer", mapping_confidence=0.8)
    elif len(gaz_dmas) > 1:
        out.update(needs_review=True, review_reason=f"text matches several DMAs {gaz_dmas}")
    elif r.get("lat") is not None:
        for b in store.table("dma_boundaries").values():
            if _point_in_polygon(r["lon"], r["lat"], b["geometry"]["coordinates"][0]):
                out.update(dma_id=b["dma_id"], mapping_method="point_in_polygon", mapping_confidence=0.7)
                break
    if out["dma_id"] is None and not out["needs_review"]:
        out.update(needs_review=True, review_reason="no DMA hint, landmark match or polygon; manual mapping needed")
    return out


def _clusters(items: list[dict]) -> list[list[dict]]:
    """Union-find over explicit duplicate_of links and text similarity within DEDUP_WINDOW."""
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int, how: str) -> None:
        a, b = find(i), find(j)
        if a != b:
            parent[max(a, b)] = min(a, b)
        items[j].setdefault("dedup_links", []).append({"with": items[i]["report_id"], "how": how})

    idx = {it["report_id"]: n for n, it in enumerate(items)}
    for n, it in enumerate(items):
        dup = it.get("duplicate_of")
        if dup in idx:
            union(idx[dup], n, "duplicate_of")
    if len(items) > 1:
        texts = [it["normalized_text"] for it in items]
        tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4)).fit_transform(texts)
        sim = cosine_similarity(tfidf)
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if sim[i, j] >= SIM_THRESHOLD and abs(items[i]["ts"] - items[j]["ts"]) <= DEDUP_WINDOW:
                    union(i, j, f"text_similarity {sim[i, j]:.2f}")
    groups: dict[int, list[dict]] = {}
    for n, it in enumerate(items):
        groups.setdefault(find(n), []).append(it)
    return sorted(groups.values(), key=lambda g: g[0]["ts"])


def analyze_all(store: DataStore, as_of: datetime) -> tuple[dict[str, RoleResult], list[dict]]:
    gaz = Gazetteer(store)
    mapped = [map_report(r, store, gaz) for r in store.table("citizen_reports").values() if r["ts"] <= as_of]
    mapped.sort(key=lambda m: m["ts"])
    window_start = as_of - timedelta(hours=REPORT_WINDOW_HOURS)
    results: dict[str, RoleResult] = {}
    by_dma: dict[str, list[dict]] = {}
    for m in mapped:
        if m["dma_id"] and m["ts"] > window_start:
            by_dma.setdefault(m["dma_id"], []).append(m)
    for dma_id, items in by_dma.items():
        clusters = _clusters(items)
        for k, g in enumerate(clusters, 1):
            for it in g:
                it["cluster"] = f"{dma_id}#C{k}"
        raw, unique = len(items), len(clusters)
        channels = Counter(it["channel"] for it in items)
        social_share = channels.get("social", 0) / raw
        dup_ratio = 1 - unique / raw
        weighted = sum(max(CHANNEL_WEIGHT.get(it["channel"], 0.5) for it in g) for g in clusters)
        score = 1 - math.exp(-weighted / 3)
        mapping_conf = sum(it["mapping_confidence"] for it in items) / raw
        conf = mapping_conf * (1 - 0.4 * dup_ratio)
        caveats = []
        if social_share > 0.6:
            conf *= 0.7
            caveats.append(f"{social_share:.0%} of reports are social-media posts; repeated posts are not independent confirmation.")
        if dup_ratio >= 0.3:
            caveats.append(f"{raw - unique} of {raw} reports are duplicates of others (explicit or text-similar).")
        conf = clip(conf, 0.0, 0.8)
        types = Counter(t for it in items for t in it["complaint_types"])
        patterns = ["report_cluster"] if unique >= 3 else ["citizen_reports"]
        if raw >= 5 and dup_ratio >= 0.3 and social_share > 0.5:
            patterns.append("possible_viral_repetition")
        ev = [
            Evidence(f"Reports in last {REPORT_WINDOW_HOURS} h", f"{raw} raw -> {unique} unique incident(s)",
                     "citizen_reports", {"raw": raw, "unique": unique,
                                         "report_ids": [it["report_id"] for it in items]}),
            Evidence("Channel mix", ", ".join(f"{c} {n}" for c, n in sorted(channels.items())), "citizen_reports",
                     dict(channels)),
            Evidence("Complaint types", ", ".join(f"{t} {n}" for t, n in types.most_common()), "derived: lexicon",
                     dict(types)),
            Evidence("Report time span", f"{fmt_ts(items[0]['ts'])} to {fmt_ts(items[-1]['ts'])}", "citizen_reports", {}),
        ]
        results[dma_id] = RoleResult(
            "reports", dma_id, score, conf, patterns, ev, caveats, data_as_of=items[-1]["ts"],
            details={"raw_count": raw, "unique_incidents": unique, "duplicate_ratio": round(dup_ratio, 2),
                     "social_share": round(social_share, 2), "mapping_confidence": round(mapping_conf, 2),
                     "clusters": [[it["report_id"] for it in g] for g in clusters],
                     "complaint_types": dict(types)})
    return results, mapped
