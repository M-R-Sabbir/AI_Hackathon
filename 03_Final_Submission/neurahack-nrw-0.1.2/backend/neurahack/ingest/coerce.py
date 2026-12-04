"""CSV strings -> typed values, driven by the official schema's property types.

Missing-value policy (documented in docs/INGESTION.md):
  * "" and the literal "null" (any case) are both treated as missing - the PDF notes that
    work_orders.csv writes a missing assignee_role as the literal string null.
  * Missing + schema allows null  -> value None.
  * Missing + schema does not     -> field omitted; the schema's "required" rule then decides.
  * A value that does not convert (e.g. "abc" for a number) is left as the raw string so the
    schema validator reports a type error. Nothing is guessed or defaulted.
"""
from __future__ import annotations

import math


def prop_types(prop: dict) -> set[str]:
    t = prop.get("type")
    if t is None:
        return {"string"} if "enum" in prop else set()
    return {t} if isinstance(t, str) else set(t)


def _to_number(v: str) -> object:
    try:
        f = float(v)
    except ValueError:
        return v
    return f if math.isfinite(f) else v


def _to_int(v: str) -> object:
    try:
        return int(v)
    except ValueError:
        return v


def coerce_row(
    raw: dict[str, str], props: dict, pipe_fields: tuple[str, ...] = ()
) -> tuple[dict, list[str], list[str]]:
    """Return (document, missing_fields, normalizations). Columns not in the schema are ignored here."""
    doc: dict = {}
    missing: list[str] = []
    notes: list[str] = []
    for col, val in raw.items():
        prop = props.get(col)
        if prop is None:
            continue
        v = val.strip()
        if v != val:
            notes.append(f"{col}:whitespace_trimmed")
        types = prop_types(prop)
        if v == "" or v.lower() == "null":
            missing.append(col)
            if "null" in types:
                doc[col] = None
            continue
        if col in pipe_fields:
            doc[col] = [t.strip() for t in v.split("|")]
        elif "integer" in types:
            doc[col] = _to_int(v)
        elif "number" in types:
            doc[col] = _to_number(v)
        else:
            doc[col] = v
    return doc, missing, notes
