"""Bundled spatial transcriptomics import against a real read-only source."""

from __future__ import annotations

from pathlib import Path

import pytest
import numpy as np
from anndata import AnnData
from fastapi.testclient import TestClient

from mechscape.io.spatial_transcriptomics import gene_values, import_source, inspect_source, spot_observations
from mechscape.io.microscopy import add_linked_layer, inspect_source as inspect_microscopy
from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.server.contracts import ModalityLayer
from mechscape.server.app import create_app


DATA_ROOT = Path(__file__).resolve().parents[2] / "omics_data"
SOURCE = next((path for path in (
    DATA_ROOT / "By-Project" / "MechScape_Paper" / "Spatial Mechanomic-spatial_transcriptomics" / "spatial_transcriptomics" / "c_d3_kj_2",
    DATA_ROOT / "spatial_transcriptomics" / "c_d3_kj_2",
) if (path / "filtered_feature_bc_matrix.h5").is_file()), DATA_ROOT / "spatial_transcriptomics" / "c_d3_kj_2")
IF_SOURCE = Path(__file__).resolve().parents[2] / "omics_data" / "multiplex_immunofluorescence" / "XWC" / "Sample-3" / "Sample_3_Fibronectin_Col1_Actin.ome.tiff"


def test_live_tps_previews_are_temporary_bounded_and_latest_candidate_commits(tmp_path):
    store = MechStore.create(tmp_path / "live.mscape.zarr", "live")
    points = np.asarray([[0, 0], [10, 0], [0, 10], [10, 10], [5, 2], [2, 5]], dtype=float)
    table = AnnData(X=np.ones((len(points), 1), dtype="float32"))
    table.obsm["spatial"] = points
    table.obs["total_counts"] = 1.0
    table.obs["detected_genes"] = 1
    store.put_modality_table(table, name="st_live")
    layer = ModalityLayer(id="live", modality="spatial_transcriptomics", name="Live", element_keys=["st_live"], coordinate_system="st_live_px", unit="source pixels", calibrated=False)
    document = load_workspace(store.path)
    document.modality_layers.append(layer)
    save_workspace(store.path, document)
    app = create_app(token="test-token")
    client = TestClient(app)
    client.headers.update({"Authorization": "Bearer test-token"})
    key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
    route = f"/projects/{key}/modalities/live/registration"
    ids = []
    for step in range(35):
        target = points + [100, -50]
        target[0, 0] += step * 0.01
        response = client.post(f"{route}/preview", json={"method": "tps", "source_points_px": points.tolist(), "target_points_um": target.tolist(), "smoothing": 0})
        assert response.status_code == 200
        preview = response.json()
        ids.append(preview["candidate_id"])
        assert len(preview["preview_spots"]) == 6
        assert preview["rms_error_um"] == pytest.approx(0, abs=1e-7)
        assert len(app.state.srv.registration_candidates) <= 32
        assert all("preview_spots" not in item for item in app.state.srv.registration_candidates.values())
    assert load_workspace(store.path).modality_layers[0].transforms == []
    assert client.post(f"{route}/commit", json={"candidate_id": ids[0]}).status_code == 404
    committed = client.post(f"{route}/commit", json={"candidate_id": ids[-1]})
    assert committed.status_code == 200
    assert len(committed.json()["transforms"]) == 1
    assert committed.json()["transforms"][0]["target_landmarks_um"] == target.tolist()
    assert np.array_equal(MechStore.open(store.path).sdata.tables["st_live"].obsm["spatial"], points)


@pytest.mark.skipif(not (SOURCE / "filtered_feature_bc_matrix.h5").is_file(), reason="real ST fixture not available")
def test_real_spatial_transcriptomics_import(tmp_path):
    matrix = SOURCE / "filtered_feature_bc_matrix.h5"
    projection = SOURCE / "Spatial-Projection.csv"
    before = [(path.stat().st_size, path.stat().st_mtime_ns) for path in (matrix, projection)]

    inspection = inspect_source(SOURCE)
    assert inspection["n_spots"] == inspection["positioned_spots"] == 1194
    assert inspection["calibrated"] is False

    store = MechStore.create(tmp_path / "st.mscape.zarr", "st")
    layer = import_source(store, SOURCE)
    assert layer.coordinate_system.endswith("_px")
    assert layer.calibrated is False
    assert layer.metadata["n_genes"] == 32285
    assert layer.element_keys[0] in store.sdata.tables

    expression = gene_values(store, layer, "Actb")
    assert expression["gene_name"] == "Actb"
    assert expression["total_spots"] == 1194
    assert len(expression["spots"]) == 1194
    assert max(spot["value"] for spot in expression["spots"]) > 0

    page = spot_observations(store, layer, offset=10, limit=20)
    assert page["coordinate_system"] == layer.coordinate_system
    assert page["unit"] == "source pixels"
    assert page["total_spots"] == 1194
    assert len(page["spots"]) == 20
    assert page["spots"][0]["total_counts"] >= 0
    assert page["spots"][0]["detected_genes"] >= 0

    reopened = MechStore.open(store.path)
    assert reopened.sdata.tables[layer.element_keys[0]].n_obs == 1194
    assert load_workspace(store.path).modality_layers[0].id == layer.id
    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})
    key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
    assert client.get(f"/projects/{key}/modalities").json()["layers"][0]["id"] == layer.id
    assert client.get(f"/projects/{key}/modalities/{layer.id}/gene", params={"q": "Actb"}).json()["total_spots"] == 1194
    spots = client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"offset": 10, "limit": 20})
    assert spots.status_code == 200
    assert spots.json()["spots"] == page["spots"]
    assert client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"limit": 20001}).status_code == 422
    assert client.get(f"/projects/{key}/modalities/missing/spots").status_code == 404
    assert client.get(f"/projects/{key}/modalities/{layer.id}/reference-image").status_code == 200
    assert before == [(path.stat().st_size, path.stat().st_mtime_ns) for path in (matrix, projection)]


@pytest.mark.skipif(not (SOURCE / "filtered_feature_bc_matrix.h5").is_file(), reason="real ST fixture not available")
def test_spatial_registration_preview_commit_and_activation(tmp_path):
    store = MechStore.create(tmp_path / "registration.mscape.zarr", "registration")
    layer = import_source(store, SOURCE)
    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})
    key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
    original = client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"limit": 4}).json()["spots"]
    source = [[spot["x"], spot["y"]] for spot in original]
    target = [[0.5 * x - 0.2 * y + 100, 0.1 * x + 0.8 * y - 50] for x, y in source]
    route = f"/projects/{key}/modalities/{layer.id}/registration"

    assert client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"frame": "stage_um"}).status_code == 422
    assert client.post(f"{route}/preview", json={"source_points_px": source[:2], "target_points_um": target[:2]}).status_code == 422
    preview = client.post(f"{route}/preview", json={"source_points_px": source, "target_points_um": target})
    assert preview.status_code == 200
    candidate = preview.json()
    assert candidate["rms_error_um"] == pytest.approx(0, abs=1e-8)
    assert client.post(f"{route}/commit", json={"candidate_id": "unknown"}).status_code == 404
    committed = client.post(f"{route}/commit", json={"candidate_id": candidate["candidate_id"]})
    assert committed.status_code == 200
    transform_id = committed.json()["active_transform_id"]
    assert transform_id in committed.json()["transform_ids"]
    overlaid = client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"frame": "stage_um", "limit": 4}).json()
    assert overlaid["coordinate_system"] == "stage_um"
    assert overlaid["unit"] == "um"
    for spot, expected in zip(overlaid["spots"], target):
        assert [spot["x"], spot["y"]] == pytest.approx(expected, abs=1e-8)
    assert client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"limit": 4}).json()["spots"] == original
    assert client.post(f"{route}/activate", json={"transform_id": None}).json()["active_transform_id"] is None
    assert client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"frame": "stage_um"}).status_code == 422
    assert client.post(f"{route}/activate", json={"transform_id": transform_id}).json()["active_transform_id"] == transform_id


@pytest.mark.skipif(not (SOURCE / "filtered_feature_bc_matrix.h5").is_file(), reason="real ST fixture not available")
def test_manual_affine_registration_preserves_source_and_has_no_landmark_rms(tmp_path):
    store = MechStore.create(tmp_path / "manual-registration.mscape.zarr", "manual-registration")
    layer = import_source(store, SOURCE)
    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})
    key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
    route = f"/projects/{key}/modalities/{layer.id}/registration"
    source = client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"limit": 1}).json()["spots"][0]
    matrix = [[0.5, 0.1, 100], [0.0, -0.5, 250], [0, 0, 1]]

    for invalid in ([[0, 0, 0], [0, 0, 0], [0, 0, 1]], [[1, 0, 0], [0, 1, 0]], [[1, 0, 0], [0, 1, 0], [0, 0, 2]]):
        assert client.post(f"{route}/preview", json={"method": "manual_affine", "affine": invalid}).status_code == 422
    assert client.post(f"{route}/preview", json={"method": "unknown", "affine": matrix}).status_code == 422

    candidate_response = client.post(f"{route}/preview", json={"method": "manual_affine", "affine": matrix})
    assert candidate_response.status_code == 200
    candidate = candidate_response.json()
    assert candidate["rms_error_um"] is None
    assert candidate["source_landmarks_px"] == []
    committed_response = client.post(f"{route}/commit", json={"candidate_id": candidate["candidate_id"]})
    assert committed_response.status_code == 200
    committed = committed_response.json()
    assert committed["transforms"][-1]["method"] == "manual_affine"
    assert committed["transforms"][-1]["rms_error_um"] is None
    result = client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"frame": "stage_um", "limit": 1}).json()["spots"][0]
    assert [result["x"], result["y"]] == pytest.approx([0.5 * source["x"] + 0.1 * source["y"] + 100, -0.5 * source["y"] + 250])
    assert client.get(f"/projects/{key}/modalities/{layer.id}/spots", params={"limit": 1}).json()["spots"][0] == source


@pytest.mark.skipif(not IF_SOURCE.is_file(), reason="real IF fixture not available")
def test_real_if_companion_metadata_is_detected_without_loading_pixels(tmp_path):
    before = (IF_SOURCE.stat().st_size, IF_SOURCE.stat().st_mtime_ns)
    image = inspect_microscopy(IF_SOURCE)
    assert image["channels"] == ["DAPI", "SpGreen", "SpOrange", "Cy5"]
    assert image["pixel_size_x_um"] == pytest.approx(0.273809523809524)
    assert image["pixel_size_y_um"] == pytest.approx(0.273809523809524)
    store = MechStore.create(tmp_path / "if.mscape.zarr", "if")
    layer = add_linked_layer(store, {"path": str(IF_SOURCE)})
    assert layer["channels"] == ["DAPI", "SpGreen", "SpOrange", "Cy5"]
    assert layer["pixel_size_x_um"] == pytest.approx(0.273809523809524)
    assert before == (IF_SOURCE.stat().st_size, IF_SOURCE.stat().st_mtime_ns)
