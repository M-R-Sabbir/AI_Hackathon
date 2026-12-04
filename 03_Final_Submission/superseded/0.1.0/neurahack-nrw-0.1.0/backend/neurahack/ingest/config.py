"""Paths and version constants for the ingestion layer."""
from __future__ import annotations

import os
from pathlib import Path

INGEST_VERSION = "ingest-0.1.0"

# backend/neurahack/ingest/config.py -> project root is three levels above the package.
PROJECT_ROOT = Path(__file__).resolve().parents[3]


def default_data_dir() -> Path:
    """Data_Pack location; override with NEURAHACK_DATA_DIR."""
    env = os.environ.get("NEURAHACK_DATA_DIR")
    return Path(env) if env else PROJECT_ROOT / "data" / "Data_Pack"


def default_output_dir() -> Path:
    """Where run outputs go; override with NEURAHACK_OUTPUT_DIR."""
    env = os.environ.get("NEURAHACK_OUTPUT_DIR")
    return Path(env) if env else PROJECT_ROOT / "data" / "processed"
