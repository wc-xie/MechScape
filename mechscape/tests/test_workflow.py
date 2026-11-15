"""Phase 5 — project.yaml, run_pipeline, legacy export."""

import yaml

from mechscape.io.store import MechStore
from mechscape.workflow.export import export_legacy_yaml
from mechscape.workflow.project import load_project, project_template, write_project
from mechscape.workflow.run import run_pipeline

from .conftest import SAMPLE_DIR, requires_sample, requires_tiling


def test_project_roundtrip(tmp_path):
    cfg = project_template("smpl", tmp_path / "s.mscape.zarr", tmp_path, tmp_path)
    p = write_project(cfg, tmp_path / "project.yaml")
    loaded = load_project(p)
    assert loaded.sample_id == "smpl"
    assert loaded.tilt_merge.tiling_folder == tmp_path
    assert loaded.registration.method == "landmark_affine"


@requires_sample
@requires_tiling
def test_run_pipeline_and_export(tmp_path):
    cfg = project_template(
        "c-d14-kj-2",
        tmp_path / "s.mscape.zarr",
        SAMPLE_DIR / "tiling-21.56.03.022",
        SAMPLE_DIR,
    )
    cfg.tilt_merge.output_resolution = "quarter"
    cfg.tilt_merge.use_gpu = False
    cfg.registration = None  # no landmarks in a headless test

    report = run_pipeline(cfg)
    assert report.ok
    statuses = {s.stage: s.status for s in report.stages}
    assert statuses["tilt_merge"] == "done"
    assert statuses["build_layer"] == "done"
    assert statuses["register"] == "not_configured"

    # re-run: everything cached
    report2 = run_pipeline(cfg)
    assert {s.status for s in report2.stages if s.stage != "register"} == {"skipped"}

    # legacy export loads as valid YAML with the Mechanomics key + 200 niches
    store = MechStore.open(cfg.store_path)
    out = export_legacy_yaml(store, tmp_path / "exported.yaml")
    doc = yaml.safe_load(out.read_text())
    assert "Mechanomics" in doc
    assert len(doc["Mechanomics"]["niches"]) == 200
    assert doc["Mechanomics"]["niches"][0]["channels"]["young_modulus"] is not None


@requires_sample
@requires_tiling
def test_run_pipeline_with_registration(tmp_path):
    """Full run including a landmark-configured register stage."""
    import numpy as np
    from spatialdata.transformations import get_transformation

    from mechscape import COORD_REGISTERED
    from mechscape.io.store import IMAGE_KEY
    from mechscape.preprocess.config import RegisterConfig

    cfg = project_template(
        "c-d14-kj-2", tmp_path / "s.mscape.zarr",
        SAMPLE_DIR / "tiling-21.56.03.022", SAMPLE_DIR,
    )
    cfg.tilt_merge.output_resolution = "quarter"
    cfg.tilt_merge.use_gpu = False
    # first pass without register to learn stage_um
    cfg.registration = None
    run_pipeline(cfg)
    su = MechStore.open(cfg.store_path).manifest["stage_um"]
    upp, ox, oy = su["um_per_pixel"], su["origin_x_um"], su["origin_y_um"]

    img_px = np.array([[80.0, 90.0], [700.0, 120.0], [200.0, 1100.0], [650.0, 1500.0]])
    shift = np.array([180.0, -240.0])
    site_um = img_px * upp + [ox, oy] + shift
    cfg.registration = RegisterConfig(
        method="landmark_affine",
        image_landmarks_px=[tuple(p) for p in img_px],
        site_landmarks_um=[tuple(p) for p in site_um],
    )

    report = run_pipeline(cfg)
    assert report.ok
    assert {s.stage: s.status for s in report.stages}["register"] == "done"

    store = MechStore.open(cfg.store_path)
    assert COORD_REGISTERED in get_transformation(store.sdata.images[IMAGE_KEY], get_all=True)
    assert store.provenance()["register"][-1]["metrics"]["rms_error"] < 1e-6
