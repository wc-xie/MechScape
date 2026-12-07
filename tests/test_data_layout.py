"""FAIR/RO-Crate dataset layout discovery."""

from pathlib import Path

import pytest

from mechscape.data_layout import (
    DATA_ROOT_ENV,
    DatasetLayout,
    find_dataset_root,
    is_dataset_root,
)


def _dataset(root: Path) -> Path:
    dataset = root / "omics_data"
    (dataset / "data" / "mechanomics" / "core").mkdir(parents=True)
    (dataset / "metadata").mkdir()
    (dataset / "results" / "integrated").mkdir(parents=True)
    (dataset / "ro-crate-metadata.json").write_text("{}", encoding="utf-8")
    return dataset


def test_layout_exposes_current_directories(tmp_path):
    root = _dataset(tmp_path)
    layout = DatasetLayout.from_root(root)

    assert is_dataset_root(root)
    assert layout.data == root / "data"
    assert layout.mechanomics_core == root / "data" / "mechanomics" / "core"
    assert layout.mechanomics_collections == root / "data" / "mechanomics" / "collections"
    assert layout.integrated_results == root / "results" / "integrated"


def test_discovery_finds_omics_data_sibling(tmp_path, monkeypatch):
    root = _dataset(tmp_path)
    nested = tmp_path / "source" / "package"
    nested.mkdir(parents=True)
    monkeypatch.delenv(DATA_ROOT_ENV, raising=False)

    assert find_dataset_root(nested) == root.resolve()


def test_environment_override_takes_precedence(tmp_path, monkeypatch):
    configured = _dataset(tmp_path / "configured")
    another = _dataset(tmp_path / "another")
    monkeypatch.setenv(DATA_ROOT_ENV, str(configured))

    assert find_dataset_root(another) == configured.resolve()


def test_layout_rejects_legacy_flat_tree(tmp_path):
    (tmp_path / "mechanomics").mkdir()
    with pytest.raises(ValueError, match="not a MechScape RO-Crate"):
        DatasetLayout.from_root(tmp_path)


def test_folder_picker_survives_unavailable_working_directory(tmp_path, monkeypatch):
    from mechscape.samples import find_sample_root
    from mechscape.api.filesystem import fs_roots
    root = tmp_path / "samples"
    (root / "By-Tissue").mkdir(parents=True)
    monkeypatch.setenv(DATA_ROOT_ENV, str(root))
    def unavailable(_cls):
        raise FileNotFoundError("working directory no longer exists")
    monkeypatch.setattr(Path, "cwd", classmethod(unavailable))
    assert find_dataset_root() is None
    assert find_sample_root() == root.resolve()
    assert fs_roots()["roots"][0]["path"] == root.resolve().as_posix()
