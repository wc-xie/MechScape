"""General multi-method, multi-resolution scan collection tests."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mechscape.io.jpk import JpkFile
from mechscape.io.scans import (
    ScanDiscovery,
    discover_scan_collections,
    frequency_layer_key,
    local_to_stage,
    read_scan_pixels,
    processed_tsv_issues,
)
from mechscape.io.store import MechStore
from mechscape.models.config import ImportScansConfig
from mechscape.application.legacy_state import observation_matrix, scan_catalog_json, scan_image_png, sites_geojson


STAMP = "2026.09.19-13.08.15.071"
TIMESTAMP = "2026-09-19T13:08:15.071"


def _meta(path: Path, *, kind: str = "force-map", grid: tuple[int, int] = (2, 2)) -> JpkFile:
    return JpkFile(path, kind, TIMESTAMP, 100.0, 200.0, 100.0, 100.0, grid[0], grid[1], 0.0, False)


def _write_dynamic_tsv(path: Path) -> None:
    frame = pd.DataFrame({
        "Position Index": [0, 1, 2, 3],
        "X Position": [-25e-6, 25e-6, -25e-6, 25e-6],
        "Y Position": [25e-6, 25e-6 + 1e-15, -25e-6, -25e-6],
        "Young's Modulus [Pa]": [10, 20, 30, 40],
        "Oscillation Frequency [Hz]": [1, 1, 1, 1],
        "Storage Modulus E' [Pa]": [1, 2, 3, 4],
        "Loss Modulus E'' [Pa]": [5, 6, 7, 8],
        "Loss Tan": [0.1, 0.2, 0.3, 0.4],
        "Oscillation Frequency [Hz].1": [10, 10, 10, 10],
        "Storage Modulus E' [Pa].1": [11, 12, 13, 14],
        "Loss Modulus E'' [Pa].1": [15, 16, 17, 18],
        "Loss Tan.1": [1.1, 1.2, 1.3, 1.4],
    })
    frame.to_csv(path, sep="\t", index=False)


def test_discovery_classifies_frequency_data_and_measures_sampling(tmp_path: Path) -> None:
    source = tmp_path / "50um_resolution"
    source.mkdir()
    raw = source / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    processed = tmp_path / "processed-2026.09.20-10.00.00"
    processed.mkdir()
    tsv = processed / f"map-data-{STAMP}.tsv"
    _write_dynamic_tsv(tsv)

    discovery = discover_scan_collections(
        tmp_path, paths=[raw], metadata=[_meta(raw)], processed_paths=[tsv]
    )

    assert discovery.counts() == {
        "n_scan_collections": 1,
        "n_scan_acquisitions": 1,
        "n_scan_pixels": 4,
        "n_scan_positioned": 1,
        "n_scan_processed": 1,
    }
    collection = discovery.collections[0]
    assert collection.method == "microrheology"
    assert collection.source_label == "50um_resolution"
    assert collection.sampling_x_um == pytest.approx(50.0)
    assert collection.sampling_y_um == pytest.approx(50.0)
    assert collection.acquisitions[0].frequencies_hz == [1.0, 10.0]
    pixels = read_scan_pixels(collection.acquisitions[0])
    assert set(pixels.dynamic) == {1.0, 10.0}
    assert pixels.dynamic[10.0]["storage_modulus"].tolist() == [11, 12, 13, 14]
    assert sorted(pixels.frame["row"].unique()) == [0, 1]


def test_local_to_stage_honors_rotation_and_reflection(tmp_path: Path) -> None:
    raw = tmp_path / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    meta = _meta(raw)
    meta.scan_angle_rad = math.pi / 2
    meta.reflect = True
    acquisition = discover_scan_collections(
        tmp_path, paths=[raw], metadata=[meta], processed_paths=[None]
    ).acquisitions[0]
    placed = local_to_stage(acquisition, np.array([10.0]), np.array([20.0]))
    assert placed[0] == pytest.approx([80.0, 190.0])


def test_timestamp_collisions_have_order_and_relocation_stable_source_ids(tmp_path):
    names = [f"map-data-{STAMP}.jpk-force-map", f"map-data-{STAMP}(1).jpk-force-map"]
    mappings = []
    for folder, order in (("original", names), ("relocated", list(reversed(names)))):
        root = tmp_path / folder
        root.mkdir()
        paths = [root / name for name in order]
        for path in paths:
            path.touch()
        discovery = discover_scan_collections(root, paths=paths, metadata=[_meta(path) for path in paths])
        mappings.append({item.raw_path.name: item.id for item in discovery.acquisitions})
        assert len(set(mappings[-1].values())) == 2
        assert all(item.warnings and "distinct source-path identity" in item.warnings[-1] for item in discovery.acquisitions)
        assert len(discovery.warnings) == 1
    assert mappings[0] == mappings[1]


def test_import_keeps_same_timestamp_files_as_distinct_niches_and_rasters(tmp_path, monkeypatch):
    raw = [tmp_path / f"map-data-{STAMP}{suffix}.jpk-force-map" for suffix in ("", "(1)")]
    tsv = [tmp_path / f"export{index}.tsv" for index in range(2)]
    for path, export in zip(raw, tsv):
        path.touch()
        _write_dynamic_tsv(export)
    second = pd.read_csv(tsv[1], sep="\t")
    second["Young's Modulus [Pa]"] += 100
    second.to_csv(tsv[1], sep="\t", index=False)
    discovery = discover_scan_collections(tmp_path, paths=raw, metadata=[_meta(path) for path in raw], processed_paths=tsv)
    operation = __import__("mechscape.application.processing.import_scans", fromlist=["import_scans"])
    monkeypatch.setattr(operation, "discover_scan_collections", lambda *args, **kwargs: discovery)
    store = MechStore.create(tmp_path / "copies.mscape.zarr", "Copies")
    operation.import_scans(store, ImportScansConfig(base_dir=tmp_path))
    reopened = MechStore.open(store.path)
    table = reopened.sdata.tables["mech"]
    assert table.n_obs == 8 and table.obs_names.is_unique
    entries = reopened.manifest["scan_catalog"]["acquisitions"]
    assert len({entry["id"] for entry in entries}) == 2
    assert len({entry["element"] for entry in entries}) == 2
    assert all(entry["element"] in reopened.sdata.images for entry in entries)
    column = table.var_names.get_loc("young_modulus")
    for index, source in enumerate(raw):
        selected = table.obs["source_file"].astype(str) == str(source)
        np.testing.assert_allclose(table.X[selected, column], np.array([10, 20, 30, 40]) + index * 100)


def test_explicit_tsv_folder_is_exclusive_and_accepts_plain_exports(tmp_path):
    raw = tmp_path / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    auto = tmp_path / "processed-old" / f"map-data-{STAMP}.tsv"
    auto.parent.mkdir()
    _write_dynamic_tsv(auto)
    chosen = tmp_path / "Exports"
    chosen.mkdir()
    kwargs = dict(paths=[raw], metadata=[_meta(raw)], processed_paths=[auto], processed_dir=chosen)
    missing = discover_scan_collections(tmp_path, **kwargs)
    assert missing.acquisitions[0].processed_tsv is None
    assert "no matching TSV" in processed_tsv_issues(missing.acquisitions)[0]
    exported = chosen / auto.name
    _write_dynamic_tsv(exported)
    matched = discover_scan_collections(tmp_path, **kwargs)
    assert matched.acquisitions[0].processed_tsv == exported
    assert processed_tsv_issues(matched.acquisitions) == []
    pixels = read_scan_pixels(matched.acquisitions[0])
    assert pixels.static["young_modulus"].tolist() == [10, 20, 30, 40]
    assert pixels.units["young_modulus"] == "Pa"
    assert pixels.dynamic[10.0]["storage_modulus"].tolist() == [11, 12, 13, 14]


@pytest.mark.parametrize("defect, message", [
    ("short", "expected 4 rows"),
    ("duplicate", "exactly once"),
    ("coordinate", "invalid coordinates"),
    ("unsupported", "no supported"),
])
def test_explicit_tsv_validation_reports_invalid_exports(tmp_path, defect, message):
    raw = tmp_path / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    exported = tmp_path / f"map-data-{STAMP}.tsv"
    _write_dynamic_tsv(exported)
    frame = pd.read_csv(exported, sep="\t")
    if defect == "short":
        frame = frame.iloc[:2]
    elif defect == "duplicate":
        frame["Position Index"] = [0, 0, 2, 3]
    elif defect == "coordinate":
        frame["X Position"] = [0, 1, np.nan, 3]
    else:
        frame = frame[["Position Index"]]
    frame.to_csv(exported, sep="\t", index=False)
    discovery = discover_scan_collections(tmp_path, paths=[raw], metadata=[_meta(raw)], processed_dir=tmp_path)
    assert message in processed_tsv_issues(discovery.acquisitions)[0]


def test_single_pixel_acquisition_can_be_stored_without_downsampling(tmp_path):
    from spatialdata.transformations import Identity
    store = MechStore.create(tmp_path / "single.mscape.zarr", "Single")
    store.put_qi_image(np.array([[[12.]]], dtype="float32"), name="single", transformation=Identity())
    assert "single" in store.sdata.images


def test_duplicate_pairing_prefers_newest_complete_run(tmp_path: Path) -> None:
    source = tmp_path / "10um_resolution"
    source.mkdir()
    raw = source / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    older = tmp_path / "processed-2026.09.20-10.00.00" / f"map-data-{STAMP}.tsv"
    newer = tmp_path / "processed-2026.09.21-10.00.00" / f"map-data-{STAMP}.tsv"
    older.parent.mkdir(); newer.parent.mkdir()
    _write_dynamic_tsv(older)
    pd.read_csv(older, sep="\t").iloc[:2].to_csv(newer, sep="\t", index=False)

    discovery = discover_scan_collections(tmp_path, paths=[raw], metadata=[_meta(raw)])

    acquisition = discovery.acquisitions[0]
    assert acquisition.processed_tsv == older
    assert len(acquisition.processed_candidates) == 2
    assert any("Several processed results" in warning for warning in acquisition.warnings)


def test_collection_inspection_summarizes_repeated_acquisition_warnings(tmp_path: Path) -> None:
    paths = []
    metadata = []
    for index in range(3):
        raw = tmp_path / f"map-data-{index}.jpk-force-map"
        raw.touch()
        paths.append(raw)
        metadata.append(_meta(raw))

    collection = discover_scan_collections(
        tmp_path, paths=paths, metadata=metadata, processed_paths=[None, None, None]
    ).collections[0]

    warnings = collection.to_inspection()["warnings"]
    assert len(warnings) == 2
    assert warnings[0] == "3 acquisitions: No processed TSV; the pixel grid is imported with empty mechanical values."
    assert warnings[1].startswith("3 acquisitions: Acquisition timestamp")
    assert "distinct source-path identity" in warnings[1]


def test_import_scans_writes_pixels_frequency_layers_and_raster(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "10um_resolution"
    source.mkdir()
    raw = source / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    tsv = source / f"map-data-{STAMP}.tsv"
    _write_dynamic_tsv(tsv)
    discovery = discover_scan_collections(
        tmp_path, paths=[raw], metadata=[_meta(raw)], processed_paths=[tsv]
    )
    operation = __import__("mechscape.application.processing.import_scans", fromlist=["import_scans"])
    monkeypatch.setattr(operation, "discover_scan_collections", lambda _base, **_kwargs: discovery)
    monkeypatch.setattr(operation, "scan_fingerprint", lambda _discovery: "scan-test")

    store = MechStore.create(tmp_path / "scans.mscape.zarr", "Scans")
    metrics = operation.import_scans(
        store,
        ImportScansConfig(base_dir=tmp_path, include_topography=False),
    )

    assert metrics["n_sites"] == 4
    assert metrics["n_scan_acquisitions"] == 1
    table = store.sdata.tables["mech"]
    assert table.obs_names[0].startswith("scan_20260919T130815071:r000:c000")
    assert set(table.layers) == {frequency_layer_key(1), frequency_layer_key(10)}
    assert table.obs["curve_index"].tolist() == [0, 1, 2, 3]
    assert "scan_footprints" in store.sdata.shapes
    assert "mech_sites" in store.sdata.shapes
    assert len(store.sdata.images) == 1

    catalog = scan_catalog_json(store)
    assert catalog["collections"][0]["method"] == "microrheology"
    scan = catalog["acquisitions"][0]
    png, meta = scan_image_png(store, scan["id"], "storage_modulus", frequency_hz=10)
    assert png.startswith(b"\x89PNG")
    assert meta["width"] == 2 and meta["height"] == 2
    points = sites_geojson(
        store, collection_id=scan["collection_id"], frequency_hz=10, limit=10
    )
    assert points["total"] == 4
    assert points["features"][0]["properties"]["storage_modulus"] == pytest.approx(11)
    overview = sites_geojson(
        store,
        collection_id=scan["collection_id"],
        frequency_hz=10,
        channels=["storage_modulus"],
        limit=2,
    )
    assert overview["total"] == 4
    assert overview["truncated"] is True
    assert len(overview["features"]) == 2
    assert overview["channels"] == ["storage_modulus"]
    assert overview["available_channels"] == list(map(str, table.var_names))
    assert "young_modulus" not in overview["features"][0]["properties"]
    assert [feature["properties"]["pixel_row"] for feature in overview["features"]] == [0, 1]
    # Static values continue to resolve when a dynamic frequency is selected.
    matrix = observation_matrix(table, ["young_modulus", "storage_modulus"], 10)
    assert matrix[0].tolist() == pytest.approx([10, 11])


TESTICLE = Path("/Volumes/OmicsDisk/MechScape/omics_data/mechanomics/By-Tissue/Testicle")


@pytest.mark.realdata
@pytest.mark.skipif(not TESTICLE.is_dir(), reason="mounted Testicle dataset is unavailable")
def test_testicle_scan_collection_acceptance_counts() -> None:
    discovery = discover_scan_collections(TESTICLE)
    assert discovery.counts() == {
        "n_scan_collections": 3,
        "n_scan_acquisitions": 71,
        "n_scan_pixels": 70_232,
        "n_scan_positioned": 71,
        "n_scan_processed": 71,
    }
    by_method_sampling = {
        (collection.method, round(collection.sampling_x_um, 4)): collection
        for collection in discovery.collections
    }
    qi = by_method_sampling[("qi", 1.5625)]
    ten = by_method_sampling[("microrheology", 10.0)]
    fifty = by_method_sampling[("microrheology", 50.0)]
    assert (len(qi.acquisitions), qi.grid_x, qi.grid_y, sum(item.n_pixels for item in qi.acquisitions)) == (17, 64, 64, 69_632)
    assert (len(ten.acquisitions), ten.grid_x, ten.grid_y, sum(item.n_pixels for item in ten.acquisitions)) == (4, 10, 10, 400)
    assert (len(fifty.acquisitions), fifty.grid_x, fifty.grid_y, sum(item.n_pixels for item in fifty.acquisitions)) == (50, 2, 2, 200)
    expected = [1.0, 10.0, 50.0, 100.0, 250.0, 500.0]
    assert sorted({value for item in ten.acquisitions for value in item.frequencies_hz}) == expected
    assert sorted({value for item in fifty.acquisitions for value in item.frequencies_hz}) == expected
    assert qi.source_label == "1um_resolution"
    assert "1.56 µm" in qi.label
