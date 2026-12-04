"""Command-line entry point: `python -m neurahack.ingest <command>`.

Exit codes: 0 ok | 1 completed with rejections (or invalid-ingest test failed) | 2 file-level errors.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from ..datagen.history import write_generated_csv
from .config import default_data_dir, default_output_dir
from .logs import setup_logging
from .pipeline import load_baseline, load_holdout, replay_scenarios, run_invalid_ingest_test
from .report import RunReport, write_run_outputs
from .sources import SCENARIOS


def _summary_line(run: RunReport, out: Path) -> str:
    d = run.to_dict()["totals"]
    return (f"[{run.name}] status={run.status} read={d.get('rows_read', 0)} accepted={d.get('accepted', 0)} "
            f"updated={d.get('updated', 0)} rejected={d.get('rejected', 0)} "
            f"duplicates={d.get('duplicates_identical', 0)} warnings={d.get('rows_with_warnings', 0)} -> {out}")


def _exit_code(run: RunReport) -> int:
    if run.status == "partial":
        return 2
    if "invalid_ingest_test" in run.checks:
        return 0 if run.checks["invalid_ingest_test"]["passed"] else 1
    return 0 if run.status == "ok" else 1


def _finish(run: RunReport, store, out_root: Path, level: int) -> tuple[int, dict]:
    out = out_root / run.name
    manifest = write_run_outputs(out, run, store)
    print(_summary_line(run, out))
    return _exit_code(run), manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="neurahack-ingest", description="NeuraHack 2026 ingestion layer")
    p.add_argument("--data-dir", type=Path, default=default_data_dir(), help="Data_Pack directory")
    p.add_argument("--out-dir", type=Path, default=default_output_dir(), help="where run outputs are written")
    p.add_argument("--quiet", action="store_true", help="only warnings and errors on stderr")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("baseline", help="load samples/ + boundaries + labelled generated history")
    sub.add_parser("invalid-test", help="run samples/invalid_ingest.csv; every row must be rejected")
    sc = sub.add_parser("scenario", help="replay one or more scenarios on top of the baseline, in order")
    sc.add_argument("ids", nargs="+", type=str.upper, choices=sorted(SCENARIOS))
    sub.add_parser("holdout", help="optional holdout_injection.csv self-test (validation copy only)")
    sub.add_parser("generate-history", help="write the generated history CSV for inspection")
    sub.add_parser("all", help="baseline, invalid-test, each scenario, B+C together, holdout")
    args = p.parse_args(argv)

    level = logging.WARNING if args.quiet else logging.INFO
    data_dir, out_root = args.data_dir.resolve(), args.out_dir.resolve()

    def log_to(name: str) -> None:
        setup_logging(out_root / name / "ingest_log.jsonl", level)

    log_to("baseline")
    base, base_run = load_baseline(data_dir)

    if args.command == "baseline":
        return _finish(base_run, base, out_root, level)[0]
    if args.command == "generate-history":
        path = write_generated_csv(base, data_dir.parent)
        print(f"generated history written to {path}")
        return 0
    if args.command == "invalid-test":
        log_to("invalid_ingest_test")
        store, run = run_invalid_ingest_test(data_dir, base)
        code, _ = _finish(run, store, out_root, level)
        print(json.dumps(run.checks["invalid_ingest_test"], indent=2))
        return code
    if args.command == "scenario":
        log_to("scenario_" + "_".join(args.ids))
        store, run = replay_scenarios(data_dir, args.ids, base)
        return _finish(run, store, out_root, level)[0]
    if args.command == "holdout":
        log_to("holdout_validation")
        store, run = load_holdout(data_dir, base)
        return _finish(run, store, out_root, level)[0]

    # all
    results = {}
    code, m = _finish(base_run, base, out_root, level)
    results["baseline"] = {"exit": code, "status": base_run.status, "store_digest": m["store_digest"]}
    worst = code
    log_to("invalid_ingest_test")
    store, run = run_invalid_ingest_test(data_dir, base)
    code, m = _finish(run, store, out_root, level)
    results["invalid_ingest_test"] = {"exit": code, "passed": run.checks["invalid_ingest_test"]["passed"]}
    worst = max(worst, code)
    for ids in [[s] for s in sorted(SCENARIOS)] + [["B", "C"]]:
        name = "scenario_" + "_".join(ids)
        log_to(name)
        store, run = replay_scenarios(data_dir, ids, base)
        code, m = _finish(run, store, out_root, level)
        results[name] = {"exit": code, "status": run.status, "store_digest": m["store_digest"]}
        worst = max(worst, code)
    log_to("holdout_validation")
    store, run = load_holdout(data_dir, base)
    code, m = _finish(run, store, out_root, level)
    results["holdout_validation"] = {"exit": code, "status": run.status}
    worst = max(worst, code)
    (out_root / "summary.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return worst


if __name__ == "__main__":
    sys.exit(main())
