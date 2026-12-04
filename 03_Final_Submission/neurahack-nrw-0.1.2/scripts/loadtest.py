"""Closed-loop HTTP load test for the operator API (PDF section 11: "load test at modest concurrency").

Engineering decision: 10/25/50 concurrent virtual users are PROVISIONAL levels chosen by the team;
the problem statement gives no official numbers. This script only reports what it measured.

Each virtual user loops for --duration seconds over a read-heavy operator mix:
  60% GET /api/queue, 25% GET /api/queue/{dma}, 10% GET /api/status, 5% GET /api/cases
Server CPU/RSS is sampled with psutil when --pid is given (the uvicorn process).

Usage:
  python scripts/loadtest.py --base http://127.0.0.1:8000 --levels 10 25 50 --duration 30 \
      --pid <uvicorn pid> --out docs/evidence/load_test_results.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import statistics
import sys
import time
from datetime import datetime, timezone

import httpx

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

DMAS = ["DMA-GUL-014", "DMA-MDP-007", "DMA-DHN-003", "DMA-JTR-002", "DMA-BRD-005",
        "DMA-MDP-019", "DMA-MOT-012", "DMA-UTT-011"]


def pick_path(rng: random.Random) -> tuple[str, str]:
    r = rng.random()
    if r < 0.60:
        return "queue", "/api/queue"
    if r < 0.85:
        return "queue_item", f"/api/queue/{rng.choice(DMAS)}"
    if r < 0.95:
        return "status", "/api/status"
    return "cases", "/api/cases"


def pctl(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


async def user(client: httpx.AsyncClient, uid: int, deadline: float, out: list, errors: dict):
    rng = random.Random(1000 + uid)
    while time.perf_counter() < deadline:
        name, path = pick_path(rng)
        t0 = time.perf_counter()
        try:
            r = await client.get(path)
            dt = (time.perf_counter() - t0) * 1000
            ok = r.status_code == 200
            out.append((name, dt, ok))
            if not ok:
                errors[f"HTTP {r.status_code}"] = errors.get(f"HTTP {r.status_code}", 0) + 1
        except Exception as e:
            out.append((name, (time.perf_counter() - t0) * 1000, False))
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1


async def sample_proc(proc, stop: asyncio.Event, cpu: list, rss: list):
    if proc is None:
        return
    proc.cpu_percent(None)
    while not stop.is_set():
        await asyncio.sleep(0.5)
        try:
            cpu.append(proc.cpu_percent(None))
            rss.append(proc.memory_info().rss / 2**20)
        except Exception:
            return


async def run_level(base: str, users: int, duration: float, proc) -> dict:
    out: list = []
    errors: dict = {}
    cpu: list = []
    rss: list = []
    limits = httpx.Limits(max_connections=users, max_keepalive_connections=users)
    async with httpx.AsyncClient(base_url=base, timeout=10.0, limits=limits) as client:
        await client.get("/api/queue")  # warm-up
        stop = asyncio.Event()
        sampler = asyncio.create_task(sample_proc(proc, stop, cpu, rss))
        t0 = time.perf_counter()
        deadline = t0 + duration
        await asyncio.gather(*(user(client, i, deadline, out, errors) for i in range(users)))
        elapsed = time.perf_counter() - t0
        stop.set()
        await sampler
    lat = [d for _, d, _ in out]
    ok = sum(1 for *_, o in out if o)
    by_ep = {}
    for name in sorted({n for n, _, _ in out}):
        ds = [d for n, d, _ in out if n == name]
        by_ep[name] = {"requests": len(ds), "p50_ms": round(pctl(ds, 50), 2), "p95_ms": round(pctl(ds, 95), 2)}
    return {
        "concurrent_users": users,
        "duration_s": round(elapsed, 2),
        "requests": len(out),
        "successful": ok,
        "errors": len(out) - ok,
        "error_rate": round((len(out) - ok) / len(out), 4) if out else None,
        "error_breakdown": errors,
        "throughput_rps": round(len(out) / elapsed, 1),
        "latency_ms": {
            "min": round(min(lat), 2), "p50": round(pctl(lat, 50), 2), "p90": round(pctl(lat, 90), 2),
            "p95": round(pctl(lat, 95), 2), "p99": round(pctl(lat, 99), 2), "max": round(max(lat), 2),
            "mean": round(statistics.fmean(lat), 2),
        },
        "by_endpoint": by_ep,
        "server_process": ({
            "cpu_percent_mean": round(statistics.fmean(cpu), 1) if cpu else None,
            "cpu_percent_max": round(max(cpu), 1) if cpu else None,
            "rss_mb_mean": round(statistics.fmean(rss), 1) if rss else None,
            "rss_mb_max": round(max(rss), 1) if rss else None,
            "samples": len(cpu),
            "note": "psutil cpu_percent of the server process; 100% = one full core",
        } if proc else None),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--levels", type=int, nargs="+", default=[10, 25, 50])
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--pid", type=int, help="server process id for CPU/memory sampling")
    ap.add_argument("--label", default="local", help="free-text label for the target (e.g. 'local uvicorn', 'docker compose')")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    proc = psutil.Process(a.pid) if (a.pid and psutil) else None
    results = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status_of_levels": "PROVISIONAL engineering levels; PDF requires only 'modest concurrency'",
        "target": a.base, "label": a.label,
        "workload": "closed loop, no think time; 60% /api/queue, 25% /api/queue/{dma}, 10% /api/status, 5% /api/cases",
        "environment": {
            "platform": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0],
            "cpu_count_logical": os.cpu_count(),
            "memory_gb": round(psutil.virtual_memory().total / 2**30, 1) if psutil else None,
            "note": "load generator and server on the same host",
        },
        "levels": [],
    }
    for users in a.levels:
        r = asyncio.run(run_level(a.base, users, a.duration, proc))
        results["levels"].append(r)
        lm = r["latency_ms"]
        print(f"{users:>3} users: {r['requests']} req, {r['throughput_rps']} rps, errors {r['errors']}, "
              f"p50 {lm['p50']} ms, p95 {lm['p95']} ms, p99 {lm['p99']} ms"
              + (f", server CPU mean {r['server_process']['cpu_percent_mean']}%, RSS max {r['server_process']['rss_mb_max']} MB"
                 if r["server_process"] else ""))
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w") as f:
            json.dump(results, f, indent=2)
        print(f"wrote {a.out}")
    return 0 if all(l["errors"] == 0 for l in results["levels"]) else 1


if __name__ == "__main__":
    sys.exit(main())
