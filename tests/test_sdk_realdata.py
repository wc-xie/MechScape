"""Opt-in read-only inspection of the repository's real modality examples."""

import os
from pathlib import Path
import pytest

pytestmark = pytest.mark.realdata


def data_root():
    configured = os.environ.get("MECHSCAPE_TEST_DATA")
    if not configured:
        pytest.skip("Set MECHSCAPE_TEST_DATA for read-only real-data checks")
    root = Path(configured)
    return root / "omics_data" if (root / "omics_data").is_dir() else root


def source_files(root, match, limit=8):
    found = []
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and not d.endswith((".zarr", ".runtime"))
            and d not in {"archive", "cache", "results", "catalog"}
        )
        for name in sorted(files):
            p = Path(current) / name
            if not name.startswith("._") and match(p):
                found.append(p)
                if len(found) >= limit:
                    return found
    return found


def fingerprint(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def test_real_kidney_jpk_recipe_is_readable():
    root = data_root()
    tissue = root / "By-Tissue"
    kidneys = source_files(
        tissue, lambda p: "kidney" in str(p).lower() and p.name.endswith(".jpk-proc-force"), limit=1
    )
    if not kidneys:
        pytest.skip("Kidney JPK processed reference is not present")
    from mechscape.models.recipes import import_jpk_recipe

    reference = kidneys[0]
    before = fingerprint(reference)
    recipe = import_jpk_recipe(reference)
    assert recipe.nodes and recipe.source_hash and recipe.target == "jpk"
    assert fingerprint(reference) == before


def test_real_kidney_processed_tsv_is_readable():
    root = data_root()
    candidates = source_files(
        root / "By-Tissue",
        lambda p: "kidney" in str(p).lower() and p.suffix.lower() == ".tsv",
        limit=1,
    )
    if not candidates:
        pytest.skip("Kidney processed TSV is not present")
    from mechscape.io.processed_tsv import read_processed_tsv

    source = candidates[0]
    before = fingerprint(source)
    result = read_processed_tsv(source)
    assert result.n_curves > 0 and result.scalars
    assert fingerprint(source) == before


def test_real_st_source_inspection_is_read_only():
    root = data_root()
    paper = root / "By-Project" / "MechScape_Paper"
    matrices = source_files(paper, lambda p: p.name == "filtered_feature_bc_matrix.h5", limit=1)
    if not matrices:
        pytest.skip("Paper ST matrix is not present")
    from mechscape.io.spatial_transcriptomics import inspect_source

    matrix = matrices[0]
    before = fingerprint(matrix)
    inspection = inspect_source(matrix.parent)
    assert inspection["n_spots"] > 0 and inspection["n_genes"] > 0
    assert fingerprint(matrix) == before


def test_real_scils_source_inspection_is_read_only():
    root = data_root()
    paper = root / "By-Project" / "MechScape_Paper"
    from mechscape.io.scils import coordinate_exports, inspect_source, source_files as scils_files

    candidates = []
    for current, dirs, files in os.walk(paper):
        dirs[:] = [
            d for d in dirs if not d.startswith(".") and not d.endswith((".zarr", ".runtime"))
        ]
        if any(name.lower().endswith(".csv") for name in files):
            candidates.extend(coordinate_exports(Path(current)))
        if candidates:
            break
    if not candidates:
        pytest.skip("Paper SCiLS coordinate/spectrum exports are not present")
    coordinates, spectra, companion = scils_files(candidates[0])
    before = {
        p: fingerprint(p) for p in [coordinates, spectra] + ([companion] if companion else [])
    }
    inspection = inspect_source(candidates[0])
    assert inspection
    assert all(fingerprint(p) == value for p, value in before.items())
