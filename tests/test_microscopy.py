"""Linked microscopy catalog and tile rendering tests."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image

from mechscape.io.microscopy import (
    add_linked_layer,
    apply_auto_registration,
    catalog_json,
    inspect_source,
    registration_overview,
    register_layer,
    relink_layer,
    remove_layer,
    render_tile,
)


class _Store:
    def __init__(self, path: Path | None = None) -> None:
        self.manifest: dict = {}
        self.persisted = 0
        self.path = path

    def persist_attrs(self) -> None:
        self.persisted += 1


@pytest.fixture()
def rgb_ome(tmp_path: Path) -> Path:
    path = tmp_path / "small.OME.TIFF"
    yy, xx = np.mgrid[:64, :96]
    rgb = np.stack(
        [xx * 2, yy * 3, (xx + yy) % 256],
        axis=-1,
    ).astype(np.uint8)
    with tifffile.TiffWriter(path) as writer:
        writer.write(
            rgb,
            photometric="rgb",
            tile=(16, 16),
            subifds=1,
            metadata={"axes": "YXS"},
        )
        writer.write(
            rgb[::2, ::2],
            photometric="rgb",
            tile=(16, 16),
            subfiletype=1,
        )
    return path


def test_inspect_link_render_and_remove(rgb_ome: Path) -> None:
    inspected = inspect_source(rgb_ome)
    assert inspected["format"] == "ome-tiff"
    assert (inspected["width"], inspected["height"]) == (96, 64)
    assert len(inspected["levels"]) == 2
    assert inspected["channels"] == ["Red", "Green", "Blue", "Gray"]

    store = _Store()
    layer = add_linked_layer(store, {"path": str(rgb_ome)})
    assert store.persisted == 1
    assert layer["registered"] is False
    assert layer["offline"] is False

    png = render_tile(store, layer["id"], 0, 0, 0, "composite", 1, 99, "viridis", 1)
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG"
    assert image.size == (256, 256)

    gray = render_tile(store, layer["id"], 0, 0, 0, "Gray", 1, 99, "gray", 1)
    assert Image.open(io.BytesIO(gray)).size == (256, 256)

    with pytest.raises(ValueError, match="outside"):
        render_tile(store, layer["id"], 0, 1, 0, "composite", 1, 99, "viridis", 1)
    with pytest.raises(ValueError, match="unavailable"):
        render_tile(store, layer["id"], 0, 0, 0, "missing", 1, 99, "viridis", 1)

    remove_layer(store, layer["id"])
    assert catalog_json(store)["layers"] == []


def test_manual_registration_allows_reflection_and_relink(rgb_ome: Path, tmp_path: Path) -> None:
    store = _Store()
    layer = add_linked_layer(store, {"path": str(rgb_ome)})
    affine = [[0.25, 0, -100], [0, -0.25, 200], [0, 0, 1]]
    metrics = register_layer(store, layer["id"], {"method": "manual", "affine": affine})
    assert metrics["jacobian_det_mean"] < 0
    registered = catalog_json(store)["layers"][0]
    assert registered["registered"] is True
    assert registered["display_transform"]["affine"] == affine

    replacement = tmp_path / "replacement.ome.tif"
    replacement.write_bytes(rgb_ome.read_bytes())
    relinked = relink_layer(store, layer["id"], replacement)
    assert relinked["source_path"] == str(replacement.resolve())
    assert relinked["offline"] is False


def test_catalog_reports_offline_and_changed_sources(rgb_ome: Path) -> None:
    store = _Store()
    layer = add_linked_layer(store, {"path": str(rgb_ome)})
    rgb_ome.write_bytes(rgb_ome.read_bytes() + b"changed")
    assert catalog_json(store)["layers"][0]["source_changed"] is True
    rgb_ome.unlink()
    assert catalog_json(store)["layers"][0]["offline"] is True


def test_linked_source_follows_relocated_project_folder(rgb_ome: Path, tmp_path: Path) -> None:
    old_source = tmp_path / "old-layout" / "small.OME.TIFF"
    old_source.parent.mkdir()
    old_source.write_bytes(rgb_ome.read_bytes())
    store_path = tmp_path / "new-layout" / "spatial_mechanomics" / "sample.mscape.zarr"
    store_path.parent.mkdir(parents=True)
    store = _Store(store_path)
    layer = add_linked_layer(store, {"path": str(old_source)})

    relocated = store_path.parent.parent / "microscopy" / old_source.name
    relocated.parent.mkdir()
    old_source.rename(relocated)

    display = catalog_json(store)["layers"][0]
    assert display["offline"] is False
    assert display["source_relocated"] is True
    assert display["resolved_source_path"] == str(relocated)
    png = render_tile(store, layer["id"], 0, 0, 0, "composite", 1, 99, "viridis", 1)
    assert Image.open(io.BytesIO(png)).size == (256, 256)


def test_rejects_appledouble_and_unknown_formats(tmp_path: Path) -> None:
    apple_double = tmp_path / "._slide.svs"
    apple_double.write_bytes(b"metadata")
    with pytest.raises(ValueError, match="AppleDouble"):
        inspect_source(apple_double)
    with pytest.raises(ValueError, match="SVS or OME-TIFF"):
        inspect_source(tmp_path / "slide.tif")


def test_registration_overview_uses_source_full_pixel_coordinates(rgb_ome: Path) -> None:
    store = _Store()
    layer = add_linked_layer(store, {"path": str(rgb_ome)})
    overview, overview_to_full = registration_overview(layer, max_dimension=256)
    assert overview.shape[:2] == (64, 96)
    assert np.allclose(overview_to_full, np.eye(3))


def test_apply_auto_registration_is_compare_and_swap(
    rgb_ome: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _Store()
    layer = add_linked_layer(store, {"path": str(rgb_ome)})
    initial = [[0.25, 0, -100], [0, -0.25, 200], [0, 0, 1]]
    register_layer(store, layer["id"], {"method": "manual", "affine": initial})
    monkeypatch.setattr("mechscape.science.registration.auto_registration.target_revision", lambda _: "bf-r1")
    candidate = {
        "provider_id": "transmodality_mi_v1",
        "algorithm_version": "1.0.0",
        "source_signature": layer["source_signature"],
        "initial_registration_revision": 1,
        "target_revision": "bf-r1",
        "baseline_metrics": {"tissue_dice": 0.7},
        "warnings": [],
        "variants": {
            "affine": {
                "affine": [[0.25, 0, -90], [0, -0.25, 190], [0, 0, 1]],
                "thin_plate_spline": None,
                "metrics": {"tissue_dice": 0.85},
            }
        },
    }
    applied = apply_auto_registration(store, layer["id"], candidate, "affine")
    assert applied["registration"]["method"] == "auto"
    assert applied["registration_revision"] == 2
    assert applied["features_stale"] is True
    assert len(applied["registration_history"]) == 1
    with pytest.raises(RuntimeError, match="changed after this preview"):
        apply_auto_registration(store, layer["id"], candidate, "affine")
