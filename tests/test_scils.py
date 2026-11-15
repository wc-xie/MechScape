"""SCiLS identifiers, numeric preservation, isolation, and API integration."""

import csv
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from mechscape.io.scils import import_source, inspect_source, ion_values
from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace
from mechscape.api.app import create_app
from mechscape.application.imports.multimodal import discover, import_modality


def write_scils(folder, *, rows=None, offset=1):
    folder.mkdir(parents=True, exist_ok=True)
    coordinates = folder / "RC3.csv"
    coordinates.write_text("# Object ID: fixture\nSpot index;x;y\n10;1;2\n20;3;4\n30;5;6\n")
    spectra = folder / "RC3-Root Mean Square.csv"
    with spectra.open("w", newline="") as handle:
        handle.write("# Object ID: fixture\n# Normalization: Root Mean Square\n")
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["m/z", f"Spot {30 + offset}", f"Spot {10 + offset}", f"Spot {20 + offset}"])
        writer.writerows(rows if rows is not None else [[100, 30, 10, 20], [101, 3, 1, 2]])
    return coordinates, spectra


def test_inspection_does_not_assume_units_and_import_preserves_id_mapping(tmp_path):
    coordinates, _ = write_scils(tmp_path / "source")
    inspection = inspect_source(coordinates)
    assert inspection["spot_index_offset"] == 1
    assert inspection["coordinate_unit"] == "source units"
    assert not inspection["calibrated"]
    store = MechStore.create(tmp_path / "test.mscape.zarr", "test")
    layer = import_source(store, coordinates)
    table = store.sdata.tables[layer.element_keys[0]]
    assert table.obs_names.tolist() == ["Spot 10", "Spot 20", "Spot 30"]
    np.testing.assert_equal(table.X, [[10, 1], [20, 2], [30, 3]])
    np.testing.assert_equal(table.obsm["spatial"], [[1, 2], [3, 4], [5, 6]])
    assert table.obs["spectrum_spot_index"].tolist() == [11, 21, 31]
    assert table.obs["total_intensity"].tolist() == [11, 22, 33]
    assert table.uns["normalization"] == "Root Mean Square"
    values = ion_values(store, layer, "100", tolerance_ppm=0)
    assert values["matched_mz"] == [100]
    assert [spot["value"] for spot in values["spots"]] == [10, 20, 30]
    assert values["unit"] == "Root Mean Square-normalized intensity"
    assert not list(tmp_path.glob(".scils-*"))
    with pytest.raises(LookupError):
        ion_values(store, layer, "110")
    with pytest.raises(ValueError):
        ion_values(store, layer, "NaN")


def test_zero_based_spectra_and_declared_physical_coordinates(tmp_path):
    coordinates, _ = write_scils(tmp_path / "source", offset=0)
    coordinates.with_name("RC3_Metabolomics_OmicsLayer.yaml").write_text("SpatialMetabolomics:\n  niches_properties:\n    physical_scale: um\n")
    inspection = inspect_source(coordinates)
    assert inspection["calibrated"] and inspection["coordinate_unit"] == "um"
    assert inspection["spot_index_offset"] == 0


def test_import_spans_multiple_chunks_without_reordering_features(tmp_path):
    coordinates, _ = write_scils(tmp_path / "source", rows=[[100 + i, 30 + i, 10 + i, 20 + i] for i in range(130)])
    store = MechStore.create(tmp_path / "test.mscape.zarr", "test")
    layer = import_source(store, coordinates)
    table = store.sdata.tables[layer.element_keys[0]]
    assert table.shape == (3, 130)
    np.testing.assert_equal(table.X[0], np.arange(10, 140))
    np.testing.assert_equal(table.var["mz"], np.arange(100, 230))


@pytest.mark.parametrize("rows", [
    [[100, 1, 2]], [[100, 1, -2, 3]], [[100, 1, float("nan"), 3]],
    [[0, 1, 2, 3]], [[100, 1, 2, 3], [100, 2, 3, 4]], [],
])
def test_malformed_spectra_leave_no_layer_or_partial_table(tmp_path, rows):
    coordinates, _ = write_scils(tmp_path / "source", rows=rows)
    store = MechStore.create(tmp_path / "test.mscape.zarr", "test")
    with pytest.raises(ValueError):
        import_source(store, coordinates)
    assert load_workspace(store.path).modality_layers == []
    assert not store.sdata.tables
    assert not list(tmp_path.glob(".scils-*"))


def test_identifier_mismatch_and_cross_region_exports_are_rejected(tmp_path):
    coordinates, spectra = write_scils(tmp_path)
    original = spectra.read_text()
    spectra.write_text(original.replace("Spot 31", "Spot 99"))
    with pytest.raises(ValueError, match="spot IDs"):
        inspect_source(coordinates)
    spectra.write_text(original.replace("Object ID: fixture", "Object ID: other"))
    with pytest.raises(ValueError, match="Object ID"):
        inspect_source(coordinates)
    spectra.write_text(original)
    coordinates.write_text(coordinates.read_text().replace("30;5;6", "20;5;6"))
    with pytest.raises(ValueError, match="unique"):
        inspect_source(coordinates)


def test_cancellation_after_table_write_rolls_back_unpublished_data(tmp_path, monkeypatch):
    coordinates, _ = write_scils(tmp_path / "source")
    store = MechStore.create(tmp_path / "test.mscape.zarr", "test")
    original = store.put_modality_table
    cancelled = False
    def write(*args, **kwargs):
        nonlocal cancelled
        original(*args, **kwargs)
        cancelled = True
    monkeypatch.setattr(store, "put_modality_table", write)
    with pytest.raises(InterruptedError):
        import_source(store, coordinates, cancelled=lambda: cancelled)
    assert not store.sdata.tables
    assert not load_workspace(store.path).modality_layers
    assert not list(tmp_path.glob(".scils-*"))


def test_sample_discovery_import_retry_and_source_change_guard(tmp_path):
    sample = tmp_path / "sample"
    (sample / "spatial_mechanomics").mkdir(parents=True)
    _, spectra = write_scils(sample / "spatial_metabolomics")
    plan = discover(sample)
    source = next(item for item in plan["modalities"] if item["modality"] == "spatial_metabolomics")
    assert source["supported"]
    store = MechStore.create(sample / "data.mscape.zarr", "sample")
    assert not import_modality(store, source)["skipped"]
    assert import_modality(store, source)["skipped"]
    spectra.write_text(spectra.read_text() + "\n")
    with pytest.raises(ValueError, match="changed"):
        import_modality(store, source)


def test_scils_api_job_ion_map_registration_and_reopen(tmp_path):
    coordinates, _ = write_scils(tmp_path / "source")
    store = MechStore.create(tmp_path / "test.mscape.zarr", "test")
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        base = f"/projects/{key}/modalities"
        assert client.post(base + "/scils/inspect", json={"path": str(coordinates)}).status_code == 200
        listing = client.get("/fs", params={"path": str(coordinates.parent)}).json()
        assert any(item["name"] == "RC3.csv" for item in listing["entries"])
        result = client.post(base + "/scils", json={"path": str(coordinates)})
        assert result.status_code == 200, result.text
        job_id = result.json()["job_id"]
        for _ in range(150):
            job = client.get(f"/projects/{key}/jobs/{job_id}").json()
            if job["status"] not in {"queued", "running"}:
                break
            time.sleep(.03)
        assert job["status"] == "done", job
        layer = client.get(base).json()["layers"][0]
        layer_base = base + f"/{layer['id']}"
        assert client.get(layer_base + "/ion?q=100").json()["spots"][0]["value"] == 10
        assert client.get(layer_base + "/ion?q=110").status_code == 404
        assert client.get(layer_base + "/ion?q=100&limit=0").status_code == 422
        assert client.get(layer_base + "/spots?offset=1&limit=1").json()["spots"][0]["barcode"] == "Spot 20"
        assert client.get(layer_base + "/spots?frame=stage_um").status_code == 422
        preview = client.post(layer_base + "/registration/preview", json={"method": "manual_affine", "affine": [[2, 0, 10], [0, -2, 30], [0, 0, 1]]})
        assert preview.status_code == 200, preview.text
        response = client.post(layer_base + "/registration/commit", json={"candidate_id": preview.json()["candidate_id"]})
        assert response.status_code == 200
        assert client.get(layer_base + "/spots?frame=stage_um").json()["spots"][0]["x"] == 12
        source_points = [[0, 0], [10, 0], [0, 10], [10, 10], [3, 6], [6, 3]]
        for method in ("affine", "tps", "similarity", "euclidean"):
            preview = client.post(layer_base + "/registration/preview", json={"method": method,
                "source_points_px": source_points, "target_points_um": [[x + 10, y - 20] for x, y in source_points]})
            assert preview.status_code == 200, preview.text
            assert preview.json()["rms_error_um"] < 1e-8
            response = client.post(layer_base + "/registration/commit", json={"candidate_id": preview.json()["candidate_id"]})
            assert response.status_code == 200, response.text
            overlay = client.get(layer_base + "/spots?frame=stage_um").json()["spots"][0]
            np.testing.assert_allclose([overlay["x"], overlay["y"]], [11, -18], atol=1e-8)
    reopened = MechStore.open(store.path)
    saved = load_workspace(store.path).modality_layers[0]
    assert saved.active_transform_id
    np.testing.assert_equal(reopened.sdata.tables[saved.element_keys[0]].obsm["spatial"], [[1, 2], [3, 4], [5, 6]])
