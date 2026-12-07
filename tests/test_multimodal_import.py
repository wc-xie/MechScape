"""Sample-scoped omics import and nonlinear registration contracts."""

import csv
import time
from pathlib import Path

import h5py
import numpy as np
import pytest
import tifffile
from scipy import sparse
from fastapi.testclient import TestClient

from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace
from mechscape.io.spatial_transcriptomics import import_source, spot_observations
from mechscape.api.app import create_app
from mechscape.application.imports.multimodal import discover, import_modality, selected_sources
from .test_import_wizard import tsv_import_source  # noqa: F401


POINTS = np.array([[0, 0], [100, 0], [0, 100], [100, 100], [50, 30], [30, 70], [65, 80], [75, 20]], dtype=float)


def write_st(folder):
    folder.mkdir(parents=True)
    counts = sparse.csc_matrix(np.arange(24).reshape(3, 8))
    with h5py.File(folder / "filtered_feature_bc_matrix.h5", "w") as handle:
        group = handle.create_group("matrix")
        for name, data in (("data", counts.data), ("indices", counts.indices), ("indptr", counts.indptr), ("shape", counts.shape)):
            group.create_dataset(name, data=data)
        group.create_dataset("barcodes", data=np.array([f"spot-{i}".encode() for i in range(8)]))
        group.create_dataset("features/id", data=np.array([b"g1", b"g2", b"g3"]))
        group.create_dataset("features/name", data=np.array([b"Actb", b"Col1a1", b"Gapdh"]))
    with (folder / "Spatial-Projection.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Barcode", "X Coordinate", "Y Coordinate"])
        writer.writerows((f"spot-{i}", *point) for i, point in enumerate(POINTS))


def sample_tree(tmp_path):
    sample = tmp_path / "Sample"
    (sample / "spatial_mechanomics").mkdir(parents=True)
    write_st(sample / "spatial_transcriptonics-Sample")
    image = sample / "multiplex_if" / "sample.ome.tif"
    image.parent.mkdir()
    tifffile.imwrite(image, np.zeros((2, 16, 16), dtype="uint16"), ome=True, metadata={"axes": "CYX"})
    (sample / "spatial_metabolomics").mkdir()
    return sample


def test_discovery_has_selection_and_sample_boundaries(tmp_path):
    sample = sample_tree(tmp_path)
    plan = discover(sample)
    assert plan["sample_folder"] == str(sample)
    assert {item["modality"] for item in plan["modalities"]} == {"spatial_transcriptomics", "multiplex_if", "spatial_metabolomics"}
    assert sum(item["supported"] for item in plan["modalities"]) == 2
    assert all(item["relationship"] == "unknown" for item in plan["modalities"])
    assert discover(sample / "spatial_mechanomics")["modalities"] == plan["modalities"]
    assert selected_sources(plan, []) == []
    with pytest.raises(ValueError, match="changed"):
        selected_sources(plan, ["forged-source-id"])
    unsupported = next(item for item in plan["modalities"] if not item["supported"])
    with pytest.raises(ValueError) as error:
        selected_sources(plan, [unsupported["id"]])
    assert unsupported["reason"] in str(error.value)
    other = tmp_path / "Another Sample" / "spatial_mechanomics"
    other.mkdir(parents=True)
    with pytest.raises(ValueError, match="one biological sample"):
        discover(tmp_path)


def test_discovery_finds_format_named_sources_outside_curated_folder_names(tmp_path):
    sample = sample_tree(tmp_path)
    write_st(sample / "RNA export" / "filtered")
    plan = discover(sample)
    spatial = [item for item in plan["modalities"] if item["modality"] == "spatial_transcriptomics"]
    assert len(spatial) == 2
    assert all(item["supported"] for item in spatial)


def test_discovery_refreshes_sources_added_after_catalog_creation(tmp_path, monkeypatch):
    from mechscape.samples import AcquisitionSource, SampleBinding, SampleManifest
    from mechscape.server import multimodal_import
    sample = sample_tree(tmp_path)
    afm = AcquisitionSource(id="a" * 16, name="AFM", modality="mechanomics", path="Sample/spatial_mechanomics")
    binding = SampleBinding(manifest_path="", dataset_root=str(tmp_path), acquisition_id=afm.id,
        sample=SampleManifest(id="b" * 16, name="Sample", study_id="c" * 16, study_name="Test", acquisitions=[afm]))
    monkeypatch.setattr(multimodal_import, "binding_for_source", lambda _path: binding)
    plan = discover(sample)
    assert {item["modality"] for item in plan["modalities"]} == {"spatial_transcriptomics", "multiplex_if", "spatial_metabolomics"}


def test_import_is_idempotent_and_retains_unregistered_sources(tmp_path):
    sample = sample_tree(tmp_path)
    plan = discover(sample)
    selected = selected_sources(plan, [item["id"] for item in plan["modalities"] if item["supported"]])
    store = MechStore.create(sample / "data.mscape.zarr", "Sample")
    for source in selected:
        result = import_modality(store, source)
        assert not result["skipped"]
        assert import_modality(store, source)["skipped"]
    document = load_workspace(store.path)
    assert len(document.modality_layers) == 2
    assert all(layer.active_transform_id is None for layer in document.modality_layers)
    assert not next(layer for layer in document.modality_layers if layer.modality == "spatial_transcriptomics").calibrated
    assert discover(sample)["existing_project"] == str(store.path)
    spatial = next(item for item in selected if item["modality"] == "spatial_transcriptomics")
    projection = Path(spatial["path"]) / "Spatial-Projection.csv"
    projection.write_text(projection.read_text() + "\n")
    with pytest.raises(ValueError, match="source files changed"):
        import_modality(store, spatial)


def wait_import(client, job_id):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        job = client.get(f"/imports/{job_id}").json()
        if job["status"] not in {"queued", "running"}:
            return job
        time.sleep(.03)
    pytest.fail(f"Import did not finish within 60 seconds: {job}")


def test_legacy_registered_microscopy_is_adopted_without_resetting_transform(tmp_path):
    from mechscape.io.microscopy import add_linked_layer, register_layer, catalog_json
    sample = sample_tree(tmp_path)
    source = next(item for item in discover(sample)["modalities"] if item["modality"] == "multiplex_if")
    store = MechStore.create(sample / "data.mscape.zarr", "Sample")
    image = add_linked_layer(store, {"path": source["path"]})
    affine = [[0.5, 0, 120], [0, -0.5, 250], [0, 0, 1]]
    register_layer(store, image["id"], {"method": "manual", "affine": affine})
    import_modality(store, source)
    saved = catalog_json(store)["layers"][0]
    assert saved["registration"]["affine"] == affine
    assert saved["registration_revision"] == 1
    assert not load_workspace(store.path).modality_layers[0].metadata["registration_pending"]


def test_existing_project_imports_only_selected_omics(tmp_path):
    sample = sample_tree(tmp_path)
    plan = discover(sample)
    store = MechStore.create(sample / "data.mscape.zarr", "Sample")
    store.manifest["_import_source"] = str(sample / "spatial_mechanomics")
    store.persist_attrs()
    selected = next(item for item in plan["modalities"] if item["modality"] == "spatial_transcriptomics")
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        body = {"source_folder": str(sample), "selected_modality_ids": [selected["id"]]}
        route = f"/projects/{key}/imports/modalities"
        response = client.post(route, json=body)
        assert response.status_code == 200, response.text
        job = wait_import(client, response.json()["job_id"])
        assert job["status"] == "done", job.get("error")
        assert len(client.get(f"/projects/{key}/modalities").json()["layers"]) == 1
        assert client.get(f"/projects/{key}/microscopy").json()["layers"] == []
        again = wait_import(client, client.post(route, json=body).json()["job_id"])
        assert again["metrics"]["steps"][0]["status"] == "skipped"
        assert client.post(route, json={**body, "selected_modality_ids": ["unknown"]}).status_code == 400


def test_existing_modality_job_can_cancel_without_writing_data(tmp_path, monkeypatch):
    import threading
    from mechscape.server import multimodal_import
    sample = sample_tree(tmp_path)
    plan = discover(sample)
    store = MechStore.create(sample / "data.mscape.zarr", "Sample")
    selected = next(item for item in plan["modalities"] if item["modality"] == "spatial_transcriptomics")
    entered = threading.Event()
    def cancel_worker(_store, _source, *, cancelled):
        entered.set()
        deadline = time.monotonic() + 5
        while not cancelled() and time.monotonic() < deadline:
            time.sleep(.01)
        raise InterruptedError("Import cancelled")
    monkeypatch.setattr(multimodal_import, "import_modality", cancel_worker)
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        result = client.post(f"/projects/{key}/imports/modalities", json={"source_folder": str(sample), "selected_modality_ids": [selected["id"]]})
        assert result.status_code == 200
        assert entered.wait(2)
        job_id = result.json()["job_id"]
        assert client.delete(f"/imports/{job_id}").status_code == 200
        job = wait_import(client, job_id)
        assert job["status"] == "cancelled"
        assert load_workspace(store.path).modality_layers == []


def test_new_afm_import_includes_selected_modality_before_publish(tsv_import_source, monkeypatch):
    from mechscape.server import app as server_app
    from mechscape.application.processing.import_scans import import_scans
    body = tsv_import_source
    root = Path(body["source_folder"])
    write_st(root / "spatial_transcriptomics")
    plan = discover(root)
    source = plan["modalities"][0]
    monkeypatch.setattr(server_app, "_load_stage_op", lambda name: import_scans if name == "import_scans" else lambda *_a, **_k: {})
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        response = client.post("/imports", json={**body, "sample_folder": str(root), "selected_modality_ids": [source["id"]]})
        assert response.status_code == 200, response.text
        job = wait_import(client, response.json()["job_id"])
        assert job["status"] == "done", job.get("error")
    reopened = MechStore.open(root / "data.mscape.zarr")
    layer = load_workspace(reopened.path).modality_layers[0]
    assert reopened.sdata.tables[layer.element_keys[0]].n_obs == 8
    assert reopened.sdata.tables["mech"].n_obs == 4
    assert {item.modality for item in load_workspace(reopened.path).sample_binding.sample.acquisitions} == {"mechanomics", "spatial_transcriptomics"}
    assert source["id"] in {step["id"] for step in job["metrics"]["steps"]}


def test_tps_preview_persistence_and_overlay_use_full_nonlinear_mapping(tmp_path):
    folder = tmp_path / "st"
    write_st(folder)
    store = MechStore.create(tmp_path / "test.mscape.zarr", "Test")
    layer = import_source(store, folder)
    target = POINTS[:6] * [0.5, -0.7] + [200, 300]
    target[4] += [20, -15]
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        route = f"/projects/{key}/modalities/{layer.id}/registration"
        body = {"method": "tps", "source_points_px": POINTS[:6].tolist(), "target_points_um": target.tolist(), "smoothing": 0}
        response = client.post(f"{route}/preview", json=body)
        assert response.status_code == 200, response.text
        candidate = response.json()
        assert candidate["rms_error_um"] < 1e-6
        assert candidate["thin_plate_spline"]["type"] == "thin_plate_spline"
        np.testing.assert_allclose([[p["x"], p["y"]] for p in candidate["preview_spots"][:6]], target, atol=1e-6)
        original = client.get(f"/projects/{key}/modalities/{layer.id}/spots").json()["spots"]
        committed = client.post(f"{route}/commit", json={"candidate_id": candidate["candidate_id"]})
        assert committed.status_code == 200
        restored = MechStore.open(store.path)
        restored_layer = load_workspace(store.path).modality_layers[0]
        overlay = spot_observations(restored, restored_layer, frame="stage_um")
        np.testing.assert_allclose([[p["x"], p["y"]] for p in overlay["spots"][:6]], target, atol=1e-6)
        assert spot_observations(restored, restored_layer)["spots"] == original
        for invalid in ({**body, "smoothing": -1}, {**body, "source_points_px": POINTS[:4].tolist(), "target_points_um": target[:4].tolist()}, {**body, "source_points_px": [[1, 1]] * 6}):
            assert client.post(f"{route}/preview", json=invalid).status_code == 422
        assert client.post(f"{route}/activate", json={"transform_id": None}).status_code == 200
        assert client.get(f"/projects/{key}/modalities/{layer.id}/spots?frame=stage_um").status_code == 422
