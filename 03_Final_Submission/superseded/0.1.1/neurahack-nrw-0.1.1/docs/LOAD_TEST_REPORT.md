# Load-test method and results (PDF §11 "Load", §13.9)

**Status of levels.** The 10, 25 and 50 concurrent users are **provisional engineering levels** chosen by the team. The PDF asks only for "modest concurrency" and sets no thresholds. Every number below was measured on 2026-12-04 and is reproducible with the commands shown. Raw files are in `docs/evidence/`.

## 1. Path under test

**The prioritization API.** The workload mixes four requests:

| Share | Request | What it returns |
|---|---|---|
| 60% | `GET /api/queue` | Ranked queue with factors (about 14.5 KB) |
| 25% | `GET /api/queue/{dma}` | Full evidence, explanations, conflicts (about 10 KB) |
| 10% | `GET /api/status` | |
| 5% | `GET /api/cases` | Reads the SQLite case store |

- The test is closed-loop with no think time. Each virtual user sends its next request as soon as the previous one returns.
- The queue is computed by all four roles plus fusion. It is cached per state version and recomputed after any change (scenario, case action, toggle).

## 2. Environment

| Item | Value |
|---|---|
| Host | Apple M5, 10 logical CPUs, 16 GB RAM, macOS 27.2.1 |
| Python | 3.14.7, uvicorn 0.55.0, FastAPI 0.165.1, 1 worker (by design: in-memory scenario state) |
| Docker | Docker Desktop 29.7.2, VM with 10 CPUs and 7.7 GiB |
| Generator | `scripts/loadtest.py` (asyncio + httpx) and ApacheBench 2.3 (`ab -k`) as a cross-check |
| Caveat | The load generator and the server share the same host |

## 3. Results: `scripts/loadtest.py`, mixed workload, 30 s per level (local uvicorn)

File: `docs/evidence/load_test_local_run2_async.json` (current code).

| Users | Requests | Throughput (req/s) | Errors | p50 ms | p95 ms | p99 ms | max ms | Server CPU mean | Server RSS max |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 47,867 | 1,595.4 | 0 (0%) | 4.78 | 13.87 | 32.85 | 223.42 | 83.3% | 148.6 MB |
| 25 | 25,494 | 849.1 | 0 (0%) | 13.23 | 101.35 | 167.95 | 407.02 | 44.5% | 101.8 MB |
| 50 | 26,811 | 892.3 | 0 (0%) | 36.66 | 168.09 | 272.33 | 717.64 | 46.8% | 101.9 MB |

The first run, before the hot read endpoints were made `async`, gave nearly the same numbers (`load_test_local_run1_sync.json`):

| Users | Throughput (req/s) | p95 ms | p99 ms |
|---:|---:|---:|---:|
| 10 | 1,643 | 12.51 | 30.39 |
| 25 | 854 | 98.78 | 167.88 |
| 50 | 864 | 175.27 | 285.0 |

The change had no measurable effect.

### Why throughput dropped above 10 users (investigated, not assumed)

From 25 users up, server CPU fell to about 45–50% while throughput halved, so the server was not saturated. ApacheBench, a C client, was run against the same server to check this:

## 4. Cross-check: ApacheBench, `GET /api/queue` only, keep-alive, 10 s per level (local)

File: `docs/evidence/ab_api_queue.txt`.

| Concurrency | Requests | Throughput (req/s) | Failed | p50 ms | p95 ms | p99 ms | Server CPU (ps sample) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 16,538 | 1,653.3 | 0 | 6 | 6 | 10 | 97.9% |
| 25 | 16,905 | 1,689.2 | 0 | 14 | 15 | 30 | 98.9% |
| 50 | 17,253 | 1,724.0 | 0 | 28 | 30 | 45 | 99.3% |

**Interpretation.**

- The service sustains about 1,650–1,720 req/s on `/api/queue` with one worker, at about one full core. Latency grows linearly with concurrency, which is ordinary queueing at a saturated single worker.
- The drop in section 3 came from the Python load generator. It shares the host and becomes CPU-bound above 10 connections. The section 3 results are therefore a lower bound on server capacity.

## 5. Same tests against the Docker Compose deployment

Files: `load_test_docker.json`, `ab_api_queue_docker.txt` and `docker_stats_during_load.txt`.

`scripts/loadtest.py`, mixed workload, 20 s per level:

| Users | Requests | Throughput (req/s) | Errors | p50 ms | p95 ms | p99 ms |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 24,462 | 1,222.7 | 0 | 4.56 | 26.16 | 45.76 |
| 25 | 17,428 | 870.6 | 0 | 18.87 | 85.02 | 137.40 |
| 50 | 15,740 | 785.1 | 0 | 43.98 | 186.44 | 302.60 |

ApacheBench, `/api/queue`, 8 s per level:

| Concurrency | Throughput (req/s) | Failed | p95 ms | p99 ms |
|---:|---:|---:|---:|---:|
| 10 | 1,449.5 | 0 | 8 | 9 |
| 25 | 1,467.2 | 0 | 19 | 30 |
| 50 | 1,461.6 | 0 | 37 | 50 |

`docker stats` during the mixed run peaked at 79% CPU and about 106 MiB of memory for the app container.

## 6. Summary

| Level (provisional) | Errors | p95, mixed workload (local / Docker) | p95, `/api/queue` with ab (local / Docker) |
|---|---|---|---|
| 10 users | 0 | 13.9 ms / 26.2 ms | 6 ms / 8 ms |
| 25 users | 0 | 101.4 ms / 85.0 ms | 15 ms / 19 ms |
| 50 users | 0 | 168.1 ms / 186.4 ms | 30 ms / 37 ms |

- No errors at any level.
- No official latency target exists (pending confirmation), so no pass/fail claim is made against one.

**Limitations.**

- The generator and the server run on the same host.
- The tests are read-only. Writes (case actions, scenario applies) were not load-tested, and each write triggers a queue recompute of about 10 ms (Grafana: "queue recompute p95").
- Scaling: horizontal scaling would need scenario state to move out of process memory first (see `DECISIONS_AND_ASSUMPTIONS.md` D-12).

## 7. Reproduce

```bash
# local
NEURAHACK_ADMIN_TOKEN=... .venv/bin/uvicorn neurahack.api.main:app --port 8000 &
.venv/bin/python scripts/loadtest.py --levels 10 25 50 --duration 30 \
    --pid $(lsof -ti tcp:8000 -sTCP:LISTEN | head -1) --out docs/evidence/load_test_local.json
ab -k -c 25 -t 10 -n 1000000 http://127.0.0.1:8000/api/queue
# docker
docker compose up -d --build
.venv/bin/python scripts/loadtest.py --levels 10 25 50 --duration 20 --label docker --out docs/evidence/load_test_docker.json
```
