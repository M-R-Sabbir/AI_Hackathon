"""Shared types for the intelligence roles (PDF section 7)."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime

from ..ingest.store import DataStore, jsonable

POLICY_VERSION = "fusion-policy-1.0"
MODEL_VERSIONS = {
    "temporal": "temporal-1.0 (robust z-score + CUSUM vs per-DMA baseline)",
    "hydraulic": "hydraulic-1.0 (pressure events, feed freshness, work-order age rules)",
    "reports": "reports-1.0 (gazetteer mapping, char TF-IDF dedup clustering, BN/EN lexicon)",
    "impact": "impact-1.0 (multi-criteria impact + crew-capacity constraint)",
    "fallback": "fallback-ranker-1.0 (transparent rules, no models)",
}
ROLES = ("temporal", "hydraulic", "reports", "impact")
REPORT_WINDOW_HOURS = 6


@dataclass
class Evidence:
    label: str
    value: str
    source: str
    fields: dict = field(default_factory=dict)


@dataclass
class RoleResult:
    role: str
    dma_id: str
    score: float
    confidence: float
    patterns: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    status: str = "ok"
    data_as_of: datetime | None = None
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["score"] = round(self.score, 3)
        d["confidence"] = round(self.confidence, 3)
        return jsonable(d)


def clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def mad(xs: list[float]) -> float:
    m = median(xs)
    return median([abs(x - m) for x in xs])


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def data_clock(store: DataStore) -> datetime | None:
    """The platform's 'now' = latest event time in the ingested data (engineering decision D-07).

    The Data_Pack is a replay of 2025-11/12 events, so wall-clock time would make every feed look
    a year stale. All freshness/age calculations use this data clock instead.
    """
    times: list[datetime] = []
    for (_, ts) in store.table("dma_metrics"):
        times.append(ts)
    for r in store.table("citizen_reports").values():
        times.append(r["ts"])
    for e in store.table("pressure_events").values():
        times.append(e["ts_start"])
        if e.get("ts_end"):
            times.append(e["ts_end"])
    for w in store.table("work_orders").values():
        times.append(w["opened_at"])
        if w.get("closed_at"):
            times.append(w["closed_at"])
    for s in store.table("sensor_feed_status").values():
        times.append(s["last_live_at"])
    for o in store.table("metric_flag_overlays").values():
        times.append(o["applies_at"])
    return max(times) if times else None
