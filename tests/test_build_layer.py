"""Stage 2 — mechanomics layer generator."""

import os
import shutil
import zipfile

import numpy as np
import yaml

from mechscape.io.jpk import enumerate_jpk_files, find_processed_tsv, read_jpk_meta
from mechscape.io.store import TABLE_KEY, MechStore
from mechscape.application.processing.build_layer import _source_hash, build_layer
from mechscape.models.config import BuildLayerConfig, TiltMergeConfig
from mechscape.application.processing.tilt_merge import tilt_merge

from .conftest import SAMPLE_DIR, requires_sample, requires_tiling


def test_processed_tsv_falls_back_to_acquisition_group(tmp_path):
    group = tmp_path / "High-resolution QI"
    group.mkdir()
    acquisition = group / "qi-data-2026.09.11.jpk-qi-data"
    acquisition.touch()
    local_processed = group / "High-resolution QI_processed-2026.09.11"
    result_dir = local_processed / "qi-data-2026.09.11_processed-2026.09.11"
    result_dir.mkdir(parents=True)
    expected = result_dir / "qi-data-2026.09.11_processed-2026.09.11.tsv"
    expected.touch()

    unrelated = tmp_path / "sample_processed-2026.09.11"
    unrelated.mkdir()
    assert find_processed_tsv(acquisition, unrelated) == expected


def test_jpk_enumeration_skips_archival_instrument_bundle(tmp_path):
    acquisition = tmp_path / "sample.jpk-force-map"
    acquisition.touch()
    archive = tmp_path / "raw_instrument_bundle"
    archive.mkdir()
    (archive / acquisition.name).touch()
    processed = tmp_path / "sample_processed-2026.09.14"
    processed.mkdir()
    (processed / "derived.jpk-qi-image").touch()
    generated = tmp_path / "sample.mscape.zarr"
    generated.mkdir()
    (generated / "embedded.jpk-force-map").touch()
    copied = tmp_path / "copied-acquisitions"
    copied.mkdir()
    shutil.copy2(acquisition, copied / acquisition.name)
    # Some Windows shared volumes round copy2's preserved timestamp. Give both
    # files identical representable metadata, which is this deduplication key.
    for path in (acquisition, copied / acquisition.name):
        os.utime(path, (1_700_000_000, 1_700_000_000))

    assert enumerate_jpk_files(tmp_path) == [acquisition]


def test_jpk_metadata_reader_uses_global_headers_only(tmp_path):
    acquisition = tmp_path / "sample.jpk-force-map"
    prefix = "force-scan-map"
    header = "\n".join(
        [
            f"{prefix}.position-pattern.grid.ulength=0.00001",
            f"{prefix}.position-pattern.grid.vlength=0.00002",
            f"{prefix}.position-pattern.grid.ilength=4",
            f"{prefix}.position-pattern.grid.jlength=5",
            f"{prefix}.position-pattern.grid.xcenter=0.000003",
            f"{prefix}.position-pattern.grid.ycenter=0.000004",
            f"{prefix}.indexes.min=0",
            f"{prefix}.indexes.max=0",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.tip-scanner-base.reference-identifier.name=world",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.tip-scanner-base.parameters.transform.translatex=0.001",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.tip-scanner-base.parameters.transform.translatey=0.002",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.surface.reference-identifier.name=world",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.surface.parameters.transform.translatex=0.0001",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.surface.parameters.transform.translatey=0.0002",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.motor-stage-moved.parameters.transform.translatex=-0.003",
            f"{prefix}.environment.xy-scanner-position-map.coordinate-system-tree.coordinate-system-map.motor-stage-moved.parameters.transform.translatey=0.004",
        ]
    )
    with zipfile.ZipFile(acquisition, "w") as archive:
        archive.writestr("header.properties", header)
        archive.writestr("shared-data/header.properties", "channel.name=measuredHeight")
        # A malformed per-curve header demonstrates that the layer metadata
        # path does not parse unrelated segment metadata.
        archive.writestr("index/0/segments/0/segment-header.properties", "malformed")

    meta = read_jpk_meta(acquisition)

    assert np.allclose([meta.stage_x_um, meta.stage_y_um], [903.0, 1804.0])
    assert np.allclose([meta.legacy_stage_x_um, meta.legacy_stage_y_um], [-2000.0, 6000.0])
    assert (meta.scan_w_um, meta.scan_h_um) == (10.0, 20.0)
    assert (meta.grid_x, meta.grid_y) == (4, 5)


def test_source_hash_ignores_generated_project_tree(tmp_path):
    acquisition = tmp_path / "sample.jpk-force-map"
    acquisition.write_bytes(b"raw")
    processed = tmp_path / "sample_processed" / "sample_processed.tsv"
    processed.parent.mkdir()
    processed.write_text("Young's Modulus\n1\n")

    before = _source_hash([acquisition, processed])

    # Generated stores and unrelated files below base_dir are not stage inputs.
    generated = tmp_path / "sample.mscape.zarr" / "tables" / "mech"
    generated.mkdir(parents=True)
    (generated / "0.0").write_bytes(b"generated output")
    (tmp_path / "large-tissue-image.tif").write_bytes(b"unrelated")
    assert _source_hash([acquisition, processed]) == before

    processed.write_text("Young's Modulus\n2\n")
    assert _source_hash([acquisition, processed]) != before


@requires_sample
@requires_tiling
def test_build_layer_parity(tmp_path):
    store = MechStore.create(tmp_path / "s.mscape.zarr", "smpl", overwrite=True)
    tilt_merge(
        store,
        TiltMergeConfig(tiling_folder=SAMPLE_DIR / "tiling-21.56.03.022",
                        output_resolution="quarter", use_gpu=False),
    )
    m = build_layer(store, BuildLayerConfig(base_dir=SAMPLE_DIR))

    ad = store.sdata.tables[TABLE_KEY]

    # Site count remains stable, while positions follow the raw coordinate tree
    # instead of the legacy stage-plus-scanner approximation.
    legacy = yaml.safe_load((SAMPLE_DIR / "Microrheology-c-d14-kj-2_OmicsLayer.yaml").read_text())
    niches = [n for n in legacy["Mechanomics"]["niches"]
              if isinstance(n["position"]["x"], (int, float))]
    assert ad.n_obs == len(niches)
    assert ad.uns["coordinate_frame"] == "sample-surface"

    first_source = str(ad.obs.iloc[0]["source_file"])
    first_path = SAMPLE_DIR / first_source
    with zipfile.ZipFile(first_path) as archive:
        lines = archive.read("header.properties").decode("utf-8").splitlines()
    props = dict(line.split("=", 1) for line in lines if "=" in line)

    def raw_value(suffix):
        return float(next(value for key, value in props.items() if key.endswith(suffix)))

    expected = np.array([
        raw_value("tip-scanner-base.parameters.transform.translatex")
        + raw_value("position-pattern.grid.xcenter")
        - raw_value("motor-stage-moved.parameters.transform.translatex"),
        raw_value("tip-scanner-base.parameters.transform.translatey")
        + raw_value("position-pattern.grid.ycenter")
        - raw_value("motor-stage-moved.parameters.transform.translatey"),
    ]) * 1e6
    assert np.allclose(ad.obsm["spatial"][0], expected)

    # channels are real vocabulary with canonical units, values populated
    assert "young_modulus" in ad.var_names
    assert (ad.var["unit"] != "unknown").all()
    assert m["n_sites_with_values"] > 0.9 * ad.n_obs

    # frequency sweep captured
    assert ad.uns["freq_sweep_hz"] == [1.0, 10.0, 100.0, 500.0]
    assert "freq_sweep_storage_modulus" in ad.obsm
    assert ad.obsm["freq_sweep_storage_modulus"].shape == (ad.n_obs, 4)

    # cache
    assert build_layer(store, BuildLayerConfig(base_dir=SAMPLE_DIR)).get("skipped") is True
    assert (store.qc_dir / "build_layer.html").exists()
