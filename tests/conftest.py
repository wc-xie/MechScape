"""Shared test fixtures."""

from __future__ import annotations

from pathlib import Path
import os

import pytest

from mechscape.data_layout import find_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET = find_dataset(Path(os.environ.get('MECHSCAPE_TEST_DATA',str(REPO_ROOT))))
SAMPLE_DIR = (
    DATASET.mechanomics_core if DATASET is not None
    else REPO_ROOT / "omics_data" / "data" / "mechanomics" / "core"
) / "HSX" / "Microrheology-c-d14-kj-2"
SAMPLE_YAML = SAMPLE_DIR / "Microrheology-c-d14-kj-2_OmicsLayer.yaml"
SAMPLE_TILING = SAMPLE_DIR / "tiling-21.56.03.022"


def _has_sample() -> bool:
    return SAMPLE_YAML.exists()


requires_sample = pytest.mark.skipif(not _has_sample(), reason="omics_data sample not present")
requires_tiling = pytest.mark.skipif(not SAMPLE_TILING.is_dir(), reason="tiling folder not present")


@pytest.fixture(scope="session")
def sample_yaml() -> Path:
    return SAMPLE_YAML


@pytest.fixture(scope="session")
def sample_tiling() -> Path:
    return SAMPLE_TILING
