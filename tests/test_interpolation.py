"""Explore spatial interpolation plugin tests."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from anndata import AnnData
from fastapi.testclient import TestClient

from mechscape.application.interpolation import (
    INTERPOLATION_PROVIDER_ID,
    interpolation_catalog_json,
    interpolation_image_png,
    provider_catalog,
    remove_interpolation,
    run_interpolation,
)
from mechscape.io.store import MechStore
from mechscape.api.app import create_app


def _interpolation_store(path: Path) -> MechStore:
    store = MechStore.create(path, "interpolation")
    yy, xx = np.meshgrid(np.arange(3, dtype=float), np.arange(3, dtype=float), indexing="ij")
    values = (xx + yy).ravel().astype("float32")
    table = AnnData(X=values[:, None])
    table.var_names = ["young_modulus"]
    table.var["quantity"] = ["Young Modulus"]
    table.var["unit"] = ["Pa"]
    table.var["frequency_dependent"] = [False]
    table.obs_names = [f"scan:r{row}:c{column}" for row in range(3) for column in range(3)]
    table.obs["niche_id"] = table.obs_names
    table.obs["collection_id"] = "collection-a"
    table.obs["sampling_x_um"] = 1.0
    table.obs["sampling_y_um"] = 1.0
    table.obsm["spatial"] = np.column_stack([xx.ravel(), yy.ravel()])
    store.put_table(table)
    store.manifest["scan_catalog"] = {
        "schema_version": "1.0",
        "collections": [{
            "id": "collection-a",
            "label": "QI · 1 µm sampling",
            "sampling_x_um": 1.0,
            "sampling_y_um": 1.0,
            "channels": ["young_modulus"],
            "dynamic_channels": [],
            "frequencies_hz": [],
        }],
        "acquisitions": [],
    }
    store.persist_attrs()
    return store


def test_provider_discovery_and_interpolation_preserves_measurements(tmp_path: Path) -> None:
    provider = next(item for item in provider_catalog() if item["id"] == INTERPOLATION_PROVIDER_ID)
    assert provider["available"] is True
    assert {item["id"] for item in provider["methods"]} == {"idw", "nearest", "gaussian"}
    store = _interpolation_store(tmp_path / "interpolation.mscape.zarr")
    original = np.asarray(store.sdata.tables["mech"].X).copy()

    layer = run_interpolation(store, {
        "collection_id": "collection-a",
        "quantity": "young_modulus",
        "method": "idw",
        "pixel_size_um": 0.5,
        "max_distance_um": 1.5,
        "neighbors": 4,
        "power": 2,
    })

    assert layer["width"] == 5 and layer["height"] == 5
    assert layer["source_points"] == 9
    assert layer["valid_pixels"] == 25
    assert np.array_equal(np.asarray(store.sdata.tables["mech"].X), original)
    catalog = interpolation_catalog_json(store)
    assert catalog["layers"][0]["corners"] is not None
    png, meta = interpolation_image_png(store, layer["id"])
    assert png.startswith(b"\x89PNG")
    assert meta["unit"] == "Pa"

    remove_interpolation(store, layer["id"])
    assert interpolation_catalog_json(store)["layers"] == []


def test_interpolation_api_job_and_render(tmp_path: Path) -> None:
    store = _interpolation_store(tmp_path / "api-interpolation.mscape.zarr")
    app = create_app(token="test-token")
    with TestClient(app) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        opened = client.post("/projects", json={"store_path": str(store.path)}).json()
        key = opened["key"]
        providers = client.get("/explore/interpolation/providers")
        assert providers.status_code == 200
        started = client.post(f"/projects/{key}/interpolations", json={
            "collection_id": "collection-a",
            "quantity": "young_modulus",
            "method": "nearest",
            "pixel_size_um": 1.0,
            "max_distance_um": 2.0,
        })
        assert started.status_code == 200, started.text
        for _ in range(100):
            status = client.get(
                f"/projects/{key}/jobs/{started.json()['job_id']}"
            ).json()
            if status["status"] not in ("queued", "running"):
                break
            time.sleep(0.02)
        assert status["status"] == "done", status.get("error")
        layer_id = status["metrics"]["layer_id"]
        catalog = client.get(f"/projects/{key}/interpolations").json()
        assert catalog["layers"][0]["id"] == layer_id
        rendered = client.get(f"/projects/{key}/interpolations/{layer_id}/image")
        assert rendered.status_code == 200
        assert rendered.content.startswith(b"\x89PNG")
        removed = client.delete(f"/projects/{key}/interpolations/{layer_id}")
        assert removed.status_code == 200
