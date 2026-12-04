"""Observability: Prometheus metrics and JSON service logs (PDF section 11, 'Observe')."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

from ..ingest.logs import JsonFormatter


class Metrics:
    def __init__(self) -> None:
        r = self.registry = CollectorRegistry()
        self.http_requests = Counter("nh_http_requests_total", "HTTP requests", ["method", "route", "status"], registry=r)
        self.http_latency = Histogram("nh_http_request_duration_seconds", "HTTP request latency", ["route"],
                                      buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5), registry=r)
        self.ingest_rows = Counter("nh_ingest_rows_total", "Ingested rows by outcome", ["source", "outcome"], registry=r)
        self.role_runs = Counter("nh_role_runs_total", "Intelligence role runs", ["role", "status"], registry=r)
        self.role_latency = Histogram("nh_role_latency_seconds", "Role latency", ["role"],
                                      buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1), registry=r)
        self.snapshot_seconds = Histogram("nh_queue_compute_seconds", "Full queue recompute time",
                                          buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2), registry=r)
        self.fusion_decisions = Counter("nh_fusion_decisions_total", "Fusion outcomes per recompute",
                                        ["mode", "next_step", "review_required"], registry=r)
        self.case_transitions = Counter("nh_case_transitions_total", "Case actions", ["action"], registry=r)
        self.review_required = Gauge("nh_queue_review_required", "Queue items needing human review", registry=r)
        self.degraded_dmas = Gauge("nh_degraded_dmas", "DMAs in degraded mode", registry=r)
        self.fallback_active = Gauge("nh_fallback_ranker_active", "1 when the fallback ranker is in use", registry=r)
        self.data_clock = Gauge("nh_data_clock_timestamp_seconds", "Latest event time in ingested data", registry=r)
        self.case_db_up = Gauge("nh_case_db_up", "1 when the case database answers", registry=r)


def setup_service_logging(level: str | None = None) -> logging.Logger:
    """JSON logs to stdout (and LOG_FILE if set) for every neurahack.* logger."""
    logger = logging.getLogger("neurahack")
    for h in list(logger.handlers):
        logger.removeHandler(h)
    logger.setLevel(getattr(logging, (level or os.environ.get("LOG_LEVEL", "INFO")).upper(), logging.INFO))
    logger.propagate = False
    fmt = JsonFormatter()
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    log_file = os.environ.get("LOG_FILE")
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    # the ingest CLI may have detached its logger; reattach to the service logger
    ing = logging.getLogger("neurahack.ingest")
    for h in list(ing.handlers):
        ing.removeHandler(h)
    ing.propagate = True
    ing.setLevel(logging.NOTSET)
    return logger


def log_event(name: str, level: int = logging.INFO, **fields: object) -> None:
    logging.getLogger("neurahack.api").log(level, name, extra={"fields": fields})
