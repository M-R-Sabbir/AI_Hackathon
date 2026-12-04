"""File readers that fail loudly with a FileLevelError instead of returning partial data."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path


class FileLevelError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _read_text(path: Path) -> str:
    if not path.is_file():
        raise FileLevelError("file_missing", f"{path.name} not found")
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise FileLevelError("file_encoding_error", f"not valid UTF-8 (byte offset {e.start})") from None
    if not text.strip():
        raise FileLevelError("file_empty", "file is empty")
    return text


def read_csv(path: Path) -> tuple[list[str], list[tuple[int, dict]]]:
    """Return (header, [(line_number, row)]). Rows keep raw strings; blank lines are skipped by csv.

    A structurally broken CSV (unterminated quote, NUL byte) rejects the whole file: once row
    boundaries cannot be trusted, no row from it can be.
    """
    return parse_csv_text(_read_text(path))


def parse_csv_text(text: str) -> tuple[list[str], list[tuple[int, dict]]]:
    """Same as read_csv for CSV content already in memory (API uploads)."""
    if not text.strip():
        raise FileLevelError("file_empty", "file is empty")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿"), newline=""), strict=True)
    try:
        header = reader.fieldnames
        if not header:
            raise FileLevelError("file_no_header", "no header row")
        names = [h.strip() for h in header]
        if any(not h for h in names):
            raise FileLevelError("file_bad_header", "empty column name in header")
        dupes = sorted({h for h in names if names.count(h) > 1})
        if dupes:
            raise FileLevelError("file_bad_header", f"duplicate column names: {dupes}")
        reader.fieldnames = names
        rows = []
        for row in reader:
            rows.append((reader.line_num, row))
    except csv.Error as e:
        raise FileLevelError("file_csv_parse_error", f"line {reader.line_num}: {e}") from None
    return names, rows


def read_json(path: Path) -> object:
    text = _read_text(path)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise FileLevelError("file_json_parse_error", f"line {e.lineno} col {e.colno}: {e.msg}") from None
