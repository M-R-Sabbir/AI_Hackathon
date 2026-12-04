"""Structured JSON logging with a PII scrub as a second line of defence (PDF section 11)."""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

LOGGER_NAME = "neurahack.ingest"
PII_KEYS = frozenset({"text", "lat", "lon"})
REDACTED = "<redacted>"


def scrub(value: object) -> object:
    """Replace any PII-named key anywhere in the structure, unless it is already redacted."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if k in PII_KEYS and v not in (None, "") and not str(v).startswith("<redacted")
                else scrub(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        payload.update(scrub(getattr(record, "fields", {})))
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(log_file: Path | None = None, level: int = logging.INFO, console: bool = True) -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    fmt = JsonFormatter()
    if console:
        sh = logging.StreamHandler(sys.stderr)
        sh.setLevel(level)
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_file, mode="w", encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    return logger


def log_event(event: str, level: int = logging.INFO, **fields: object) -> None:
    logging.getLogger(LOGGER_NAME).log(level, event, extra={"fields": fields})
