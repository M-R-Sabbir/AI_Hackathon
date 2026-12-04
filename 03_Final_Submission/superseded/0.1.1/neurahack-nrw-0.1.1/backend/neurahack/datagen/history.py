"""Generated metric history so temporal baselines cover a meaningful window.

Official requirement (PDF section 12, responsibility 3): "Extend the metrics history beyond the
starter rows (e.g. a multi-week baseline per DMA). Keep original rows unchanged; mark generated
rows as such."

Method (documented in docs/DATA_NOTE.md):
  * For each DMA, anchor on its EARLIEST official observation (before any leak / surge / billing
    event in the starter data).
  * Generate HISTORY_DAYS daily rows ending the day before that anchor.
  * consumption = anchor_consumption x (1 + weekday effect + N(0, 1%))
    inflow      = consumption + anchor_apparent_loss x (1 + N(0, 5%))
    night flow  = anchor_night_flow x (1 + N(0, 1.5%))
  * No leaks, surges or billing artifacts are injected - the history represents "normal".
  * Fixed seed per DMA (GENERATOR_SEED + CRC32 of dma_id) so output is byte-for-byte reproducible.
  * Rows go through the same validation as official rows, with origin="generated" in lineage.
"""
from __future__ import annotations

import csv
import io
import random
import zlib
from datetime import timedelta
from pathlib import Path

from ..ingest.timeutil import fmt_ts

GENERATOR_VERSION = "history-gen-1.0"
GENERATOR_SEED = 20251201
HISTORY_DAYS = 35
# Small weekday effect on consumption (Mon..Sun). Engineering assumption, not observed data.
WEEKDAY_EFFECT = (0.000, 0.004, 0.006, 0.004, -0.012, -0.008, 0.006)
GENERATED_FILE = "generated/dma_metrics_history_generated.csv"
COLUMNS = ["dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h", "inflow_kl", "data_quality_flags",
           "ground_truth_tag"]


def generate_rows(store) -> list[dict]:
    rows: list[dict] = []
    for dma_id in sorted(store.dma_ids()):
        obs = sorted((r for (d, _), r in store.table("dma_metrics").items() if d == dma_id), key=lambda r: r["ts"])
        official = [r for r in obs if store.lineage["dma_metrics"][(dma_id, r["ts"])]["origin"] == "official_sample"]
        if not official or official[0].get("inflow_kl") is None:
            continue
        anchor = official[0]
        rng = random.Random(GENERATOR_SEED + zlib.crc32(dma_id.encode()))
        cons0, nf0 = anchor["metered_consumption_kl"], anchor["night_flow_kl_h"]
        loss0 = anchor["inflow_kl"] - cons0
        day0 = anchor["ts"].replace(hour=0, minute=0, second=0, microsecond=0)
        for back in range(HISTORY_DAYS, 0, -1):
            ts = day0 - timedelta(days=back)
            cons = cons0 * (1 + WEEKDAY_EFFECT[ts.weekday()] + rng.gauss(0, 0.01))
            inflow = cons + loss0 * (1 + rng.gauss(0, 0.05))
            nf = nf0 * (1 + rng.gauss(0, 0.015))
            rows.append({
                "dma_id": dma_id,
                "ts": fmt_ts(ts),
                "metered_consumption_kl": f"{cons:.1f}",
                "night_flow_kl_h": f"{nf:.2f}",
                "inflow_kl": f"{inflow:.1f}",
                "data_quality_flags": "ok",
                "ground_truth_tag": "",
            })
    return rows


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def ingest_generated_history(ing) -> None:
    """Generate, then ingest through the normal validation path with origin='generated'."""
    from ..ingest.sources import SPECS

    rows = generate_rows(ing.store)
    rel = f"<generated:{GENERATOR_VERSION}>"
    rep = ing.run.source(rel, "dma_metrics", "generated")
    numbered = [(f"gen-{i + 1}", r) for i, r in enumerate(rows)]
    extra = {rid: {"generated": True, "generator": GENERATOR_VERSION, "seed": GENERATOR_SEED} for rid, _ in numbered}
    ing.ingest_rows(SPECS["dma_metrics"], rep, numbered, COLUMNS, rel, "generated", extra_lineage=extra)
    ing.run.checks["generated_history"] = {
        "generator": GENERATOR_VERSION,
        "seed": GENERATOR_SEED,
        "days_per_dma": HISTORY_DAYS,
        "rows": len(rows),
        "accepted": rep.accepted,
    }


def write_generated_csv(store, project_data_dir: Path) -> Path:
    path = project_data_dir / GENERATED_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_csv(generate_rows(store)), encoding="utf-8")
    return path
