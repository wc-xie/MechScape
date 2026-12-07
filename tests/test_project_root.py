"""Sample-root imports and adoption must never overwrite scientific data."""

import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from mechscape.io.project_root import binding_for_source, import_destination, publish_project, resolve_store, sample_directory
from mechscape.io.workspace import load_workspace, save_workspace, workspace_path
from mechscape.samples import bind_sample, catalog, update_sample, write_catalog
from mechscape.api.app import create_app
from mechscape.models.project import SelectionGroup
from mechscape.application.legacy_state import ServerState
from mechscape.workflow.project import load_project
from .test_samples import measurement_store, tree


def prepared(tmp_path):
    root = tree(tmp_path)
    source = root / "By-Tissue/Lung/spatial_mechanomics_WTI"
    store = measurement_store(source / "review.mscape.zarr")
    store.manifest["_import_source"] = str(source)
    store.manifest["_pipeline_config"] = {"sample_id": store.sample_id, "store_path": str(store.path), "import_scans": {"base_dir": str(source)}}
    store.persist_metadata(write_attrs=True)
    write_catalog(root)
    row = next(item for item in catalog(root)["samples"] if item["study_name"] == "Tissue atlas")
    acquisition = next(item for item in row["acquisitions"] if item["source_path"] == str(source))
    binding = bind_sample(row["manifest_path"], acquisition["id"], source)
    return root, source, store, binding


def test_adoption_preserves_store_workspace_and_root_discovery(tmp_path):
    root, source, store, binding = prepared(tmp_path)
    workspace = load_workspace(store.path)
    workspace.groups = [SelectionGroup(name="Keep", niche_ids=["n0"], note="Original annotation")]
    save_workspace(store.path, workspace)
    raw = source / "vendor.jpk-force-map"
    raw.write_bytes(b"untouched")
    before = {p.relative_to(store.path): p.read_bytes() for p in store.path.rglob("*") if p.is_file()}
    home = publish_project(store, source.parent, binding)
    assert home == source.parent
    assert resolve_store(home) == store.path
    assert resolve_store(home / "project.yaml") == store.path
    assert workspace_path(store.path) == home / "workspace.json"
    assert load_workspace(store.path).groups[0].note == "Original annotation"
    assert raw.read_bytes() == b"untouched"
    assert all((store.path / path).read_bytes() == payload for path, payload in before.items())
    row = next(item for item in catalog(root)["samples"] if item["id"] == binding.sample.id)
    assert row["project_path"] == str(home)
    assert row["manifest_path"] == str(home / "sample.yaml")
    update_sample(row["manifest_path"], {"notes": "Root owns metadata"})
    write_catalog(root)
    assert next(item for item in catalog(root)["samples"] if item["id"] == binding.sample.id)["notes"] == "Root owns metadata"
    index = yaml.safe_load((root / "catalog/library.yaml").read_text())
    assert "By-Tissue/Lung/sample.yaml" in index["samples"]


def test_relative_project_relocation_and_legacy_path_reopen(tmp_path):
    root, source, store, binding = prepared(tmp_path)
    publish_project(store, source.parent, binding)
    target = tmp_path / "moved"
    shutil.move(str(root), target)
    home = target / "By-Tissue/Lung"
    cfg = load_project(home / "project.yaml")
    assert cfg.store_path == home / "spatial_mechanomics_WTI/review.mscape.zarr"
    assert cfg.import_scans.base_dir == home / "spatial_mechanomics_WTI"
    server = ServerState()
    reopened = server.get_store(str(home))
    np.testing.assert_array_equal(reopened.sdata.tables["mech"].X, [[1.], [2.], [3.]])
    assert server.open_store(cfg.store_path) is reopened
    assert reopened.manifest["_import_source"] == str(cfg.import_scans.base_dir)
    assert load_workspace(reopened.path).sample_binding.sample.id == binding.sample.id


def test_adoption_api_root_open_and_conflict(tmp_path):
    _root, source, store, binding = prepared(tmp_path)
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        body = {"store_path": str(store.path), "sample_manifest": binding.manifest_path, "acquisition_id": binding.acquisition_id}
        adopted = client.post("/projects/adopt", json=body)
        assert adopted.status_code == 200, adopted.text
        assert adopted.json()["project_root"] == str(source.parent)
        assert client.post("/projects/adopt", json=body).status_code == 200
        for selector in ({"store_path": str(source.parent)}, {"project_yaml": str(source.parent / "project.yaml")}, {"store_path": str(store.path)}):
            opened = client.post("/projects", json=selector)
            assert opened.status_code == 200, opened.text
            assert opened.json()["n_sites"] == 3
        other = measurement_store(source / "other.mscape.zarr")
        body["store_path"] = str(other.path)
        assert client.post("/projects/adopt", json=body).status_code == 400


def test_coarse_study_does_not_become_sample_root(tmp_path):
    root = tree(tmp_path)
    write_catalog(root)
    row = next(item for item in catalog(root)["samples"] if item["name"] == "c-d3-kj-2")
    afm = next(item for item in row["acquisitions"] if item["modality"] == "mechanomics")
    binding = bind_sample(row["manifest_path"], afm["id"])
    assert sample_directory(afm["source_path"], binding) == Path(afm["source_path"])
    assert import_destination(Path(afm["source_path"]), binding) == Path(afm["source_path"]) / "data.mscape.zarr"


@pytest.mark.parametrize("occupied", ["project.yaml", "workspace.json", "sample.yaml"])
def test_adoption_never_overwrites_conflicting_metadata(tmp_path, occupied):
    _root, source, store, binding = prepared(tmp_path)
    path = source.parent / occupied
    path.write_text("conflicting: metadata\n")
    with pytest.raises(ValueError):
        publish_project(store, source.parent, binding)
    assert path.read_text() == "conflicting: metadata\n"


def test_staging_workspace_is_not_the_root_workspace(tmp_path):
    _root, source, store, binding = prepared(tmp_path)
    home = publish_project(store, source.parent, binding)
    staging = home / ".data.mscape.zarr.importing-123.zarr"
    assert workspace_path(staging) != home / "workspace.json"
    with pytest.raises(ValueError, match="already has"):
        import_destination(source, binding)


def test_direct_source_import_preserves_library_identity(tmp_path, monkeypatch):
    root = tree(tmp_path)
    monkeypatch.setenv("MECHSCAPE_DATA_ROOT", str(root))
    source = root / "By-Tissue/Lung/spatial_mechanomics_WTI"
    proposed = binding_for_source(source)
    assert proposed is not None
    assert sample_directory(source, proposed) == source.parent
    write_catalog(root)
    pinned = binding_for_source(source)
    assert pinned.sample.id == proposed.sample.id
    assert pinned.acquisition_id == proposed.acquisition_id
    assert pinned.manifest_path.endswith("sample.yaml")


def test_missing_root_store_is_not_recreated(tmp_path):
    _root, source, store, binding = prepared(tmp_path)
    publish_project(store, source.parent, binding)
    shutil.rmtree(store.path)
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        response = client.post("/projects", json={"project_yaml": str(source.parent / "project.yaml")})
        assert response.status_code == 400
        assert "missing" in response.json()["detail"]
    assert not store.path.exists()


def test_new_schema_resolves_missing_paths_relative_to_project(tmp_path):
    path = tmp_path / "project.yaml"
    path.write_text(yaml.safe_dump({"mechscape_project": {"schema_version": "0.2", "sample_id": "New", "store_path": "data.mscape.zarr"}}))
    assert load_project(path).store_path == tmp_path / "data.mscape.zarr"


@pytest.mark.parametrize("reference", [
    "../other.mscape.zarr", "/tmp/other.mscape.zarr", "C:\\data\\other.mscape.zarr",
    "C:/data/other.mscape.zarr", "C:other.mscape.zarr", "//server/share/other.mscape.zarr",
])
def test_root_store_cannot_escape_sample(tmp_path, reference):
    path = tmp_path / "project.yaml"
    path.write_text(yaml.safe_dump({"sample_project": {"sample_uid": "a" * 16, "acquisition_id": "b" * 16}, "mechscape_project": {"store_path": reference}}))
    with pytest.raises(ValueError, match="inside"):
        resolve_store(tmp_path)
