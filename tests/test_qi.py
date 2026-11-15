"""Optional high-resolution QI discovery, placement, storage, and API tests."""

from __future__ import annotations

import json

import importlib
import math
from pathlib import Path

import numpy as np
import pytest

from mechscape.io.jpk import JpkFile
from mechscape.io.qi import (
    QiDiscovery,
    QiImageData,
    QiRoiSource,
    canonical_qi_channel,
    discover_qi_rois,
    image_corners,
    is_qi_acquisition_path,
    qi_folder_candidates,
    qi_pixel_to_stage,
)
from mechscape.io.store import MechStore
from mechscape.io.snapshot import create_snapshot, extract_snapshot
from mechscape.models.config import ImportQiConfig
from mechscape.application.legacy_state import qi_channel_range, qi_image_png, qi_rois_json


TIMESTAMP = "2026-08-29T16:29:10.033"
STAMP = "2026.08.29-16.29.10.033"


def _metadata(path: Path, *, positioned: bool = True, angle: float = 0.0, reflect: bool = False):
    return JpkFile(
        path,
        "qi-data",
        TIMESTAMP,
        100.0 if positioned else None,
        200.0 if positioned else None,
        40.0,
        20.0,
        4,
        2,
        angle,
        reflect,
    )


def test_qi_discovery_pairs_timestamps_and_normalizes_margin(tmp_path, monkeypatch):
    root = tmp_path / "HIGH Resolution_qi"
    root.mkdir()
    raw = root / f"qi-data-{STAMP}.jpk-qi-data"
    topography = root / f"qi-fit-{STAMP}.jpk-qi-image"
    processed = root / "High-resolution QI_processed-2026.09.01-10.00.00" / "Magrin" / f"qi-data-{STAMP}_processed-2026.09.01-10.00.00" / f"qi-data-{STAMP}_processed-2026.09.01-10.00.00.jpk-qi-image"
    processed.parent.mkdir(parents=True)
    for path in (raw, topography, processed):
        path.touch()
    # AppleDouble and deprecated copies must never become ROIs.
    (root / f"._qi-fit-{STAMP}.jpk-qi-image").touch()
    deprecated = root / "_deprecated"
    deprecated.mkdir()
    (deprecated / f"qi-fit-{STAMP}.jpk-qi-image").touch()
    monkeypatch.setattr("mechscape.io.qi.read_jpk_meta", lambda path: _metadata(path))

    result = discover_qi_rois(root)

    assert result.counts() == {
        "n_qi_rois": 1,
        "n_qi_positioned": 1,
        "n_qi_processed": 1,
        "n_qi_unplaced": 0,
    }
    roi = result.rois[0]
    assert roi.raw_path == raw
    assert roi.topography_path == topography
    assert roi.processed_path == processed
    assert roi.label == "Margin"
    assert roi.source_label == "Magrin"
    assert qi_folder_candidates(tmp_path) == [root.resolve()]
    assert is_qi_acquisition_path(raw)


def test_qi_discovery_keeps_incomplete_topography_unplaced(tmp_path):
    root = tmp_path / "High-resolution QI"
    root.mkdir()
    topography = root / f"qi-fit-{STAMP}.jpk-qi-image"
    topography.touch()

    result = discover_qi_rois(root)

    assert result.counts()["n_qi_unplaced"] == 1
    assert result.rois[0].label == "Unplaced"
    assert result.rois[0].processed is False
    assert any("topography channels only" in warning for warning in result.rois[0].warnings)


def test_qi_channel_names_separate_preview_and_processed_adhesion():
    assert canonical_qi_channel("4-adhesion_trace", "topography") == "adhesion_preview"
    assert canonical_qi_channel("9-adhesion", "processed") == "adhesion"
    assert canonical_qi_channel("1-measuredHeight_trace", "topography") == "measured_height"
    assert canonical_qi_channel("5-young-modulus", "processed") == "young_modulus"


@pytest.mark.parametrize("reflect", [False, True])
def test_qi_affine_places_rotated_and_reflected_pixel_edges(tmp_path, reflect):
    meta = _metadata(tmp_path / "raw.jpk-qi-data", angle=math.pi / 2, reflect=reflect)
    transform = qi_pixel_to_stage(meta, width=4, height=2)
    corners = np.asarray(image_corners(transform, 4, 2))

    assert np.allclose(corners.mean(axis=0), [100.0, 200.0])
    assert np.isclose(np.linalg.norm(corners[3] - corners[0]), 40.0)
    assert np.isclose(np.linalg.norm(corners[1] - corners[0]), 20.0)
    # Reflection changes handedness while preserving placement and scan size.
    cross = np.cross(corners[1] - corners[0], corners[3] - corners[0])
    assert bool(cross > 0) is reflect


def test_import_qi_stores_float_images_catalog_and_rendering(tmp_path, monkeypatch):
    root = tmp_path / "High-resolution QI"
    root.mkdir()
    raw = root / f"qi-data-{STAMP}.jpk-qi-data"
    top = root / f"qi-fit-{STAMP}.jpk-qi-image"
    processed = root / f"qi-data-{STAMP}_processed-2026.09.01-10.00.00.jpk-qi-image"
    for path in (raw, top, processed):
        path.touch()
    roi = QiRoiSource(
        id="qi_20260829T162910033",
        timestamp=TIMESTAMP,
        raw_path=raw,
        topography_path=top,
        processed_path=processed,
        metadata=_metadata(raw),
        label="Core",
        source_label="Core",
    )
    roi.metadata.legacy_stage_x_um = -300.0
    roi.metadata.legacy_stage_y_um = 400.0
    discovery = QiDiscovery(root, [roi])
    operation = importlib.import_module("mechscape.application.processing.import_qi")
    monkeypatch.setattr(operation, "discover_qi_rois", lambda _folder: discovery)
    monkeypatch.setattr(operation, "lightweight_qi_fingerprint", lambda _discovery: "fingerprint")

    def fake_image(_path, *, source):
        if source == "topography":
            return QiImageData(
                np.arange(8, dtype="float32").reshape(1, 2, 4),
                [{"name": "measured_height", "label": "Measured height", "unit": "nm", "raw_name": "measuredHeight", "source": source}],
            )
        return QiImageData(
            np.arange(8, 16, dtype="float32").reshape(1, 2, 4),
            [{"name": "young_modulus", "label": "Young's modulus", "unit": "Pa", "raw_name": "young-modulus", "source": source}],
        )

    monkeypatch.setattr(operation, "read_qi_image", fake_image)
    from spatialdata.transformations import Identity, get_transformation

    store = MechStore.create(tmp_path / "qi.mscape.zarr", "QI")
    store.put_image(np.zeros((32, 32, 3), dtype="uint8"), um_per_pixel=1, origin_x_um=0, origin_y_um=0)
    store.manifest["stage_um"] = {"coordinate_frame": "legacy-unspecified"}
    store.set_registered_transform(Identity())
    store.manifest["registration"] = {"method": "test"}
    store.persist_metadata(write_attrs=True)

    metrics = operation.import_qi(store, ImportQiConfig(qi_folder=root))

    assert metrics["n_qi_rois"] == 1
    assert set(store.sdata.images) == {"tissue", f"{roi.id}_topography", f"{roi.id}_processed"}
    assert "qi_rois" in store.sdata.shapes
    assert store.manifest["qi_catalog"]["rois"][0]["default_channel"] == "young_modulus"
    assert store.manifest["qi_catalog"]["placement_frame"] == "legacy-instrument"
    assert np.allclose(
        np.asarray(store.manifest["qi_catalog"]["rois"][0]["corners_stage_um"]).mean(axis=0),
        [-300.0, 400.0],
    )
    assert np.asarray(store.sdata.images[f"{roi.id}_processed"]["scale0"]["image"]).dtype == np.float32

    catalog = qi_rois_json(store)
    assert catalog["rois"][0]["corners"] is not None
    registered_catalog = qi_rois_json(store, "registered")
    assert np.allclose(registered_catalog["rois"][0]["corners"], catalog["rois"][0]["corners"])
    transforms = get_transformation(store.sdata.images[f"{roi.id}_processed"], get_all=True)
    assert "registered" in transforms
    png, meta = qi_image_png(store, roi.id, "young_modulus", low=0, high=100)
    assert png.startswith(b"\x89PNG")
    assert meta["unit"] == "Pa"
    assert meta["corners"] is not None
    # Each channel knows which source image (and footprint) it is drawn from.
    assert set(catalog["rois"][0]["channel_corners"]) == {"measured_height", "young_modulus"}
    # Pooled contrast across ROIs, and absolute limits shared by every map.
    shared = qi_channel_range(store, "young_modulus", low=0, high=100)
    assert shared["value_min"] == pytest.approx(8) and shared["value_max"] == pytest.approx(15)
    assert shared["n_rois"] == 1 and shared["unit"] == "Pa"
    _, fixed = qi_image_png(store, roi.id, "young_modulus", vmin=0.0, vmax=100.0)
    assert fixed["value_min"] == 0.0 and fixed["value_max"] == 100.0
    with pytest.raises(ValueError, match="No positioned QI map"):
        qi_channel_range(store, "missing")
    logged = qi_channel_range(store, "young_modulus", low=0, high=100, log=True)
    assert logged["log"] is True and logged["value_min"] == pytest.approx(8)
    png_log, log_meta = qi_image_png(store, roi.id, "young_modulus", vmin=8.0, vmax=15.0, log=True)
    assert png_log.startswith(b"\x89PNG") and log_meta["log"] is True

    with pytest.raises(LookupError, match="No QI ROI"):
        qi_image_png(store, "missing", "young_modulus")
    with pytest.raises(ValueError, match="not available"):
        qi_image_png(store, roi.id, "missing")

    fastapi = pytest.importorskip("fastapi")
    del fastapi
    from fastapi.testclient import TestClient
    from mechscape.api.app import create_app

    client = TestClient(create_app(token="qi-token"))
    client.headers.update({"Authorization": "Bearer qi-token"})
    opened = client.post("/projects", json={"store_path": str(store.path)}).json()
    key = opened["key"]
    response = client.get(f"/projects/{key}/qi-rois")
    assert response.status_code == 200
    assert response.json()["rois"][0]["id"] == roi.id
    response = client.get(
        f"/projects/{key}/qi-rois/{roi.id}/image",
        params={"channel": "young_modulus", "low": 2, "high": 98, "palette": "viridis"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert client.get(f"/projects/{key}/qi-rois/missing/image", params={"channel": "height"}).status_code == 404
    assert client.get(f"/projects/{key}/qi-rois/{roi.id}/image", params={"channel": "missing"}).status_code == 400
    ranged = client.get(f"/projects/{key}/qi-rois/range", params={"channel": "young_modulus", "low": 0, "high": 100})
    assert ranged.status_code == 200 and ranged.json()["value_max"] == pytest.approx(15)
    fixed_response = client.get(
        f"/projects/{key}/qi-rois/{roi.id}/image",
        params={"channel": "young_modulus", "vmin": 0, "vmax": 50},
    )
    assert fixed_response.status_code == 200
    assert json.loads(fixed_response.headers["X-QI-Meta"])["value_max"] == 50
    assert client.get(f"/projects/{key}/qi-rois/{roi.id}/image", params={"channel": "young_modulus", "vmin": 5}).status_code == 400
    assert client.get(f"/projects/{key}/qi-rois/range", params={"channel": "missing"}).status_code == 400
    assert client.get(f"/projects/{key}/qi-rois/range", params={"channel": "young_modulus", "log": "true"}).json()["log"] is True

    snapshot = create_snapshot(store, tmp_path / "qi-snapshot", compact=True)
    restored_path = extract_snapshot(snapshot, tmp_path / "restored")
    restored = MechStore.open(restored_path)
    assert f"{roi.id}_processed" in restored.sdata.images
    assert restored.manifest["qi_catalog"]["channel_meta"]["young_modulus"]["raw_name"] == "young-modulus"

    reopened = MechStore.open(store.path)
    assert reopened.manifest["qi_catalog"]["rois"][0]["id"] == roi.id
    cached = operation.import_qi(reopened, ImportQiConfig(qi_folder=root))
    assert cached["skipped"] is True
