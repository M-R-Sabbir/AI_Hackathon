"""Strict RFC 3339 timestamp parsing. All competition timestamps are UTC (PDF section 12)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_RFC3339 = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$"
)


def parse_ts(value: object) -> datetime | None:
    """Return an aware datetime, or None if the value is not a valid RFC 3339 date-time."""
    if not isinstance(value, str) or not _RFC3339.match(value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:  # e.g. month 13, Feb 30
        return None


def is_utc(dt: datetime) -> bool:
    return dt.utcoffset() == timedelta(0)


def fmt_ts(dt: datetime) -> str:
    """Canonical UTC form used in every output: 2025-12-01T00:00:00Z."""
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
