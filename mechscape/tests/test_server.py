"""Phase 6 — mechscape-server."""

import io
import json
import time

import numpy as np
import pytest
from anndata import AnnData

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from mechscape.io.store import MechStore  # noqa: E402
from mechscape.io.microscopy import add_linked_layer, register_layer  # noqa: E402
from mechscape.migrate import migrate_layer  # noqa: E402
from mechscape.server.app import _exit_when_stream_closes, _key, create_app  # noqa: E402

from .conftest import SAMPLE_YAML, requires_sample  # noqa: E402


def test_parent_watchdog_exits_at_eof():
    exits = []

    _exit_when_stream_closes(io.BytesIO(b"owned by desktop"), exits.append)

    assert exits == [0]


def test_empty_project_opens_with_empty_sites(tmp_path):
    store = MechStore.create(tmp_path / "empty.mscape.zarr", "empty")
    # External macOS volumes can put this AppleDouble companion beside the
    # store. It must not make a folder with one real project look ambiguous.
    (tmp_path / "._empty.mscape.zarr").write_bytes(b"metadata")
    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})

    opened = client.post("/projects", json={"store_path": str(tmp_path)})

    assert opened.status_code == 200
    assert opened.json()["n_sites"] == 0
    sites = client.get(f"/projects/{opened.json()['key']}/sites")
    assert sites.status_code == 200
    assert sites.json() == {
        "type": "FeatureCollection",
        "features": [],
        "channels": [],
    }


def test_tissue_manual_affine_replaces_saved_registration(tmp_path):
    """Saving a second tissue transform must survive API reload and reopen."""
    path = tmp_path / "manual-affine.mscape.zarr"
    store = MechStore.create(path, "manual-affine")
    store.put_image(
        np.zeros((32, 24, 3), dtype="uint8"),
        um_per_pixel=1.0,
        origin_x_um=0.0,
        origin_y_um=0.0,
    )
    store.manifest["stage_um"] = {
        "um_per_pixel": 1.0,
        "origin_x_um": 0.0,
        "origin_y_um": 0.0,
    }
    store.persist_attrs()
    table = AnnData(X=np.ones((3, 1), dtype="float32"))
    table.var_names = ["young_modulus"]
    table.obs["niche_id"] = ["a", "b", "c"]
    table.obsm["spatial"] = np.asarray([[0.0, 0.0], [24.0, 0.0], [0.0, 32.0]])
    store.put_table(table)

    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})
    opened = client.post("/projects", json={"store_path": str(path)}).json()
    key = opened["key"]
    image_px = [[0.0, 0.0], [24.0, 0.0], [0.0, 32.0]]
    first = client.post(
        f"/projects/{key}/register",
        json={"method": "landmark_affine", "image_px": image_px, "site_um": image_px},
    )
    assert first.status_code == 200

    expected = np.asarray([[1.15, 0.08, 17.0], [-0.04, 0.92, -11.0], [0.0, 0.0, 1.0]])
    target = [
        (expected @ np.asarray([x, y, 1.0]))[:2].tolist()
        for x, y in image_px
    ]
    second = client.post(
        f"/projects/{key}/register",
        json={"method": "landmark_affine", "image_px": image_px, "site_um": target},
    )
    assert second.status_code == 200
    meta = json.loads(
        client.get(f"/projects/{key}/image", params={"cs": "registered"}).headers["X-Image-Meta"]
    )
    assert np.allclose(meta["affine"], expected)

    reopened = TestClient(create_app(token="reopen-token"))
    reopened.headers.update({"Authorization": "Bearer reopen-token"})
    reopened_key = reopened.post("/projects", json={"store_path": str(path)}).json()["key"]
    reopened_meta = json.loads(
        reopened.get(
            f"/projects/{reopened_key}/image", params={"cs": "registered"}
        ).headers["X-Image-Meta"]
    )
    assert np.allclose(reopened_meta["affine"], expected)
    saved = reopened.get(f"/projects/{reopened_key}").json()["registration"]
    assert saved["method"] == "landmark_affine"
    assert saved["params"]["image_landmarks_px"] == image_px
    assert saved["params"]["site_landmarks_um"] == target


def test_auto_registration_job_previews_then_applies(tmp_path, monkeypatch):
    import tifffile

    from mechscape.align import auto_registration

    path = tmp_path / "automatic.mscape.zarr"
    store = MechStore.create(path, "automatic")
    store.put_image(
        np.full((48, 64, 3), 220, dtype="uint8"),
        um_per_pixel=1.0,
        origin_x_um=0.0,
        origin_y_um=0.0,
    )
    slide = tmp_path / "slide.ome.tif"
    tifffile.imwrite(slide, np.full((48, 64, 3), 120, dtype="uint8"), photometric="rgb")
    layer = add_linked_layer(store, {"path": str(slide)})
    register_layer(store, layer["id"], {"method": "manual", "affine": np.eye(3).tolist()})

    class FakeProvider:
        provider_id = auto_registration.PROVIDER_ID
        display_name = "test"
        description = "test"

        def available(self):
            return True, ""

        def run(self, opened, source_layer, *, progress, cancelled):
            progress("affine", 0.5, "testing candidate")
            return {
                "candidate_id": "candidate-test",
                "provider_id": self.provider_id,
                "algorithm_version": "test",
                "created_at": time.time(),
                "source_signature": source_layer["source_signature"],
                "initial_registration_revision": 1,
                "target_revision": auto_registration.target_revision(opened),
                "target_kind": "tissue",
                "baseline_metrics": {"tissue_dice": 0.7},
                "variants": {
                    "affine": {
                        "affine": [[1, 0, 2], [0, 1, -3], [0, 0, 1]],
                        "thin_plate_spline": None,
                        "metrics": {"tissue_dice": 0.8},
                    }
                },
                "recommended_variant": "affine",
                "warnings": [],
            }

    monkeypatch.setitem(
        auto_registration._PROVIDERS, auto_registration.PROVIDER_ID, FakeProvider()
    )
    app = create_app(token="test-token")
    with TestClient(app) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        opened = client.post("/projects", json={"store_path": str(path)}).json()
        key = opened["key"]
        started = client.post(
            f"/projects/{key}/microscopy/{layer['id']}/auto-registration",
            json={"provider_id": auto_registration.PROVIDER_ID, "target_kind": "tissue"},
        )
        assert started.status_code == 200
        for _ in range(50):
            status = client.get(
                f"/projects/{key}/jobs/{started.json()['job_id']}"
            ).json()
            if status["status"] not in ("queued", "running"):
                break
            time.sleep(0.01)
        assert status["status"] == "done", status.get("error")
        candidate = status["metrics"]["candidate"]
        applied = client.post(
            f"/projects/{key}/microscopy/{layer['id']}/auto-registration/apply",
            json={"candidate_id": candidate["candidate_id"], "variant": "affine"},
        )
        assert applied.status_code == 200, applied.text
        saved = client.get(f"/projects/{key}/microscopy").json()["layers"][0]
        assert saved["registration"]["method"] == "auto"
        assert saved["registration_revision"] == 2


@pytest.fixture
def client_and_key(tmp_path):
    store = migrate_layer(SAMPLE_YAML, tmp_path / "s.mscape.zarr", overwrite=True)
    app = create_app(token="test-token")
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer test-token"})
    r = c.post("/projects", json={"store_path": str(store.path)})
    assert r.status_code == 200
    return c, r.json()["key"]


@requires_sample
def test_auth_required(tmp_path):
    store = migrate_layer(SAMPLE_YAML, tmp_path / "s.mscape.zarr", overwrite=True)
    c = TestClient(create_app(token="secret"))
    assert c.post("/projects", json={"store_path": str(store.path)}).status_code == 401


@requires_sample
def test_project_summary_and_sites(client_and_key):
    c, key = client_and_key
    summary = c.get(f"/projects/{key}").json()
    assert summary["sample_id"] == "Microrheology-c-d14-kj-2"
    assert summary["n_sites"] == 200
    assert "young_modulus" in summary["channels"] or "v_deflection" in summary["channels"]

    gj = c.get(f"/projects/{key}/sites").json()
    assert gj["type"] == "FeatureCollection"
    assert len(gj["features"]) == 200
    assert gj["features"][0]["geometry"]["type"] == "Point"


@requires_sample
def test_image_endpoint(client_and_key):
    c, key = client_and_key
    r = c.get(f"/projects/{key}/image", params={"cs": "stage_um"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    meta = json.loads(r.headers["X-Image-Meta"])
    assert set(meta["bounds_um"]) == {"min_x", "max_x", "min_y", "max_y"}


@requires_sample
def test_register_via_api(client_and_key):
    c, key = client_and_key
    summary = c.get(f"/projects/{key}").json()
    # synth landmark pairs = pure translation
    store_path = summary["path"]
    from mechscape.io.store import MechStore

    su = MechStore.open(store_path).manifest["stage_um"]
    upp, ox, oy = su["um_per_pixel"], su["origin_x_um"], su["origin_y_um"]
    img_px = [[100, 100], [900, 200], [300, 1400], [800, 1700]]
    shift = np.array([250.0, -180.0])
    site_um = [list(np.array(p) * upp + [ox, oy] + shift) for p in img_px]

    r = c.post(f"/projects/{key}/register",
               json={"method": "landmark_affine", "image_px": img_px, "site_um": site_um})
    assert r.status_code == 200
    assert r.json()["rms_error"] < 1e-6
    assert c.get(f"/projects/{key}").json()["registered"] is True


@requires_sample
def test_register_rejects_collinear_landmarks(client_and_key):
    c, key = client_and_key
    points = [[0, 0], [10, 10], [20, 20]]
    r = c.post(
        f"/projects/{key}/register",
        json={"method": "landmark_affine", "image_px": points, "site_um": points},
    )
    assert r.status_code == 400
    assert "degenerate geometry" in r.json()["detail"]


@requires_sample
def test_manual_niche_positions_roundtrip(client_and_key):
    c, key = client_and_key
    first = c.get(f"/projects/{key}/sites").json()["features"][0]
    niche_id = first["properties"]["niche_id"]
    x0, y0 = first["geometry"]["coordinates"]

    moved = c.put(f"/projects/{key}/sites/positions", json={
        "positions": [{"niche_id": niche_id, "x": x0 + 12.5, "y": y0 - 4.0}],
        "reason": "test",
    })
    assert moved.status_code == 200, moved.text
    assert moved.json()["moved"] == 1
    assert moved.json()["edited_total"] == 1

    detail = c.get(f"/projects/{key}/sites/{niche_id}").json()
    assert detail["coordinates"]["x"] == pytest.approx(x0 + 12.5)
    assert detail["original_coordinates"]["x"] == pytest.approx(x0)
    feature = next(item for item in c.get(f"/projects/{key}/sites").json()["features"]
                   if item["properties"]["niche_id"] == niche_id)
    assert feature["properties"]["position_edited"] is True

    unknown = c.put(f"/projects/{key}/sites/positions", json={"positions": [{"niche_id": "nope", "x": 0, "y": 0}]})
    assert unknown.status_code == 400

    reset = c.post(f"/projects/{key}/sites/positions/reset", json={"niche_ids": [niche_id]})
    assert reset.status_code == 200, reset.text
    assert reset.json()["moved"] == 1
    restored = c.get(f"/projects/{key}/sites/{niche_id}").json()
    assert restored["coordinates"]["x"] == pytest.approx(x0)
    assert restored["original_coordinates"] is None


@requires_sample
def test_delete_and_restore_niches(client_and_key):
    c, key = client_and_key
    ids = [item["properties"]["niche_id"] for item in c.get(f"/projects/{key}/sites").json()["features"]]
    total = len(ids)
    deleted = c.post(f"/projects/{key}/sites/delete", json={"niche_ids": ids[:3], "reason": "test"})
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["remaining"] == total - 3
    remaining = {item["properties"]["niche_id"] for item in c.get(f"/projects/{key}/sites").json()["features"]}
    assert remaining.isdisjoint(ids[:3])
    assert c.get(f"/projects/{key}").json()["n_sites"] == total - 3
    assert c.get(f"/projects/{key}/sites/deleted").json()["total"] == 3
    assert c.get(f"/projects/{key}/sites/{ids[0]}").status_code == 404
    restored = c.post(f"/projects/{key}/sites/restore", json={})
    assert restored.status_code == 200, restored.text
    assert restored.json()["restored"] == 3
    after = [item["properties"]["niche_id"] for item in c.get(f"/projects/{key}/sites").json()["features"]]
    assert after == ids
