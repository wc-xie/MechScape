"""Stage 1 — optical tilt merge."""

import numpy as np
from spatialdata.transformations import get_transformation

from mechscape import COORD_STAGE_UM
from mechscape.io.store import IMAGE_KEY, MechStore
from mechscape.models.config import TiltMergeConfig
from mechscape.application.processing.tilt_merge import tilt_merge
from mechscape._backends.bioafm_image_merger.calibration import parse_calibration_file

from .conftest import requires_tiling


@requires_tiling
def test_tilt_merge_parity_and_cache(sample_tiling, tmp_path):
    store = MechStore.create(tmp_path / "s.mscape.zarr", "smpl", overwrite=True)
    cfg = TiltMergeConfig(
        tiling_folder=sample_tiling, output_resolution="quarter",
        downsample_factors=(10,), use_gpu=False,
    )
    metrics = tilt_merge(store, cfg)
    assert metrics["n_tiles"] == 63
    assert IMAGE_KEY in store.sdata.images
    assert COORD_STAGE_UM in get_transformation(store.sdata.images[IMAGE_KEY], get_all=True)

    # Bounds are in the sample-surface frame: camera region minus stage motion.
    calibrations = [
        parse_calibration_file(path)
        for path in sample_tiling.glob("optical-calibration-*.jpk-opt-cal")
    ]
    expected = {
        "min_x": min(c.region_x - c.stage_x for c in calibrations) * 1e6,
        "max_x": max(c.region_x - c.stage_x + c.region_width for c in calibrations) * 1e6,
        "min_y": min(c.region_y - c.stage_y for c in calibrations) * 1e6,
        "max_y": max(c.region_y - c.stage_y + c.region_height for c in calibrations) * 1e6,
    }
    ours = store.manifest["stage_um"]["canvas_bounds_um"]
    for k in ("min_x", "max_x", "min_y", "max_y"):
        assert np.isclose(ours[k], expected[k])
    assert store.manifest["stage_um"]["coordinate_frame"] == "sample-surface"

    # content-hash cache: second run is a no-op
    assert tilt_merge(store, cfg).get("skipped") is True
    # ...unless forced
    assert tilt_merge(store, cfg, force=True).get("skipped") is not True

    assert (store.qc_dir / "tilt_merge.html").exists()
