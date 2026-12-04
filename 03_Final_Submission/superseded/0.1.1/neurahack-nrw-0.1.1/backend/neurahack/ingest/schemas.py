"""Loads the official JSON schemas from Data_Pack/schemas and validates documents against them."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from .issues import Issue
from .timeutil import parse_ts

_REQUIRED_MSG = re.compile(r"^'(.+?)' is a required property$")


def _format_checker() -> FormatChecker:
    checker = FormatChecker(formats=())

    @checker.checks("date-time")
    def _date_time(instance: object) -> bool:
        return not isinstance(instance, str) or parse_ts(instance) is not None

    return checker


class SchemaRegistry:
    def __init__(self, schema_dir: Path):
        self.schema_dir = schema_dir
        self._schemas: dict[str, dict] = {}
        self._validators: dict[str, Draft202012Validator] = {}
        self.digests: dict[str, str] = {}
        self._checker = _format_checker()

    def schema(self, name: str) -> dict:
        if name not in self._schemas:
            path = self.schema_dir / name
            raw = path.read_bytes()
            schema = json.loads(raw.decode("utf-8"))
            Draft202012Validator.check_schema(schema)
            self._schemas[name] = schema
            self._validators[name] = Draft202012Validator(schema, format_checker=self._checker)
            self.digests[name] = hashlib.sha256(raw).hexdigest()
        return self._schemas[name]

    def properties(self, name: str) -> dict:
        return self.schema(name).get("properties", {})

    def required(self, name: str) -> list[str]:
        return list(self.schema(name).get("required", []))

    def timestamp_fields(self, name: str) -> list[str]:
        return [f for f, p in self.properties(name).items() if p.get("format") == "date-time"]

    def raw_errors(self, name: str, doc: object) -> list[ValidationError]:
        self.schema(name)
        errors = self._validators[name].iter_errors(doc)
        return sorted(errors, key=lambda e: ([str(p) for p in e.path], str(e.validator)))

    def validate(self, name: str, doc: object, pii_fields: tuple[str, ...] = ()) -> list[Issue]:
        return [to_issue(e, pii_fields) for e in self.raw_errors(name, doc)]


def to_issue(err: ValidationError, pii_fields: tuple[str, ...] = (), skip_path: int = 0) -> Issue:
    """Convert a jsonschema error to an Issue; skip_path drops a leading container path (e.g. sensors/0)."""
    path = [str(p) for p in list(err.path)[skip_path:]]
    field = ".".join(path) or None
    if err.validator == "required":
        m = _REQUIRED_MSG.match(err.message)
        if m:
            field = ".".join(path + [m.group(1)])
    message = err.message
    top = path[0] if path else field
    if top in pii_fields:
        message = f"value failed the '{err.validator}' check (value redacted)"
    return Issue(code=f"schema_{err.validator}", message=message, field=field, source="schema")
