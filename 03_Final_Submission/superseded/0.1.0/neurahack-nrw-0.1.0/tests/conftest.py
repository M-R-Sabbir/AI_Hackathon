import shutil
from pathlib import Path

import pytest

from neurahack.ingest import load_baseline
from neurahack.ingest.config import PROJECT_ROOT

DATA_DIR = PROJECT_ROOT / "data" / "Data_Pack"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    assert (DATA_DIR / "samples" / "dma_master.csv").is_file(), "Data_Pack not unpacked into data/Data_Pack"
    return DATA_DIR


@pytest.fixture(scope="session")
def baseline(data_dir):
    store, run = load_baseline(data_dir)
    return store, run


@pytest.fixture
def pack_copy(tmp_path, data_dir) -> Path:
    """A writable copy of the Data_Pack for corruption tests (the real copy is never modified)."""
    dst = tmp_path / "Data_Pack"
    shutil.copytree(data_dir, dst)
    return dst
