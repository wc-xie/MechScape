"""Regression tests for JPK and optical sample-surface coordinates."""

from pathlib import Path

import numpy as np
from PIL import Image

from mechscape._paths import ensure_tools_on_path
from mechscape.io.jpk import enumerate_jpk_files

ensure_tools_on_path()

from bioafm_image_merger.calibration import OpticalCalibration  # noqa: E402
from bioafm_image_merger.merger import TissueImageMerger, orient_camera_image  # noqa: E402
from jpkreader.dynamic_metadata import create_dynamic_metadata  # noqa: E402


def _add_tree_node(properties, tree_prefix, name, parent, *, tx=0.0, ty=0.0):
    base = f"{tree_prefix}.{name}"
    properties[f"{base}.reference-identifier.name"] = parent
    properties[f"{base}.parameters.transform.scalex"] = 1.0
    properties[f"{base}.parameters.transform.scaley"] = 1.0
    properties[f"{base}.parameters.transform.shearx"] = 0.0
    properties[f"{base}.parameters.transform.sheary"] = 0.0
    properties[f"{base}.parameters.transform.translatex"] = tx
    properties[f"{base}.parameters.transform.translatey"] = ty


def test_jpk_map_center_is_expressed_in_surface_coordinates():
    prefix = "force-scan-map"
    tree = (
        f"{prefix}.environment.xy-scanner-position-map."
        "coordinate-system-tree.coordinate-system-map"
    )
    properties = {
        f"{prefix}.position-pattern.grid.xcenter": -3.0e-6,
        f"{prefix}.position-pattern.grid.ycenter": 5.0e-6,
    }
    _add_tree_node(properties, tree, "motor-stage-base", "world")
    _add_tree_node(
        properties,
        tree,
        "motor-stage-moved",
        "motor-stage-base",
        tx=-3.1e-3,
        ty=2.9e-3,
    )
    _add_tree_node(properties, tree, "surface", "motor-stage-moved")
    _add_tree_node(properties, tree, "scanner-motor-base", "world")
    _add_tree_node(properties, tree, "scanner-motor-moved", "scanner-motor-base")
    _add_tree_node(
        properties,
        tree,
        "tip-scanner-base",
        "scanner-motor-moved",
        tx=28.0e-6,
        ty=-64.0e-6,
    )

    _, accessor = create_dynamic_metadata(properties)
    surface = accessor.get_surface_position()

    # q_surface = (tip_base + grid_center) - motor_stage
    assert np.isclose(surface["x"], 3.125e-3)
    assert np.isclose(surface["y"], -2.959e-3)
    assert surface["coordinate_frame"] == "sample-surface"
    simple = accessor.to_simple_dict()
    assert simple["surface_position"] == simple["stage_position"]


def test_recursive_jpk_enumeration_ignores_appledouble(tmp_path):
    nested = tmp_path / "organ" / "sample"
    nested.mkdir(parents=True)
    real = nested / "map.jpk-force-map"
    real.touch()
    (nested / "._map.jpk-force-map").touch()
    (nested / "image.jpk-qi-image").touch()
    (nested / "qi-fit-2026.09.11.jpk-qi-image").touch()
    processed = nested / "sample_processed-2026.09.11"
    processed.mkdir()
    (processed / "fit.jpk-qi-image").touch()

    assert enumerate_jpk_files(tmp_path) == [
        nested / "image.jpk-qi-image",
        real,
    ]


def _calibration(tmp_path: Path, snapshot_id: int, **values) -> OpticalCalibration:
    image_file = tmp_path / f"snapshot-{snapshot_id:03d}.jpg"
    image_file.touch()
    defaults = {
        "image_width": 2,
        "image_height": 2,
        "region_x": 0.0,
        "region_y": 0.0,
        "region_width": 2.0,
        "region_height": 2.0,
        "stage_x": 0.0,
        "stage_y": 0.0,
        "rotation_deg": 0.0,
    }
    defaults.update(values)
    return OpticalCalibration(
        snapshot_id=snapshot_id,
        transform_matrix=np.eye(2),
        calibration_file=tmp_path / f"optical-calibration-{snapshot_id:03d}.jpk-opt-cal",
        image_file=image_file,
        timestamp="",
        **defaults,
    )


def test_optical_bounds_use_opposite_stage_sign(tmp_path):
    merger = TissueImageMerger(str(tmp_path), use_gpu=False)
    merger.calibrations = [
        _calibration(
            tmp_path,
            1,
            region_x=1.0,
            region_y=2.0,
            region_width=3.0,
            region_height=4.0,
            stage_x=10.0,
            stage_y=20.0,
        ),
        _calibration(
            tmp_path,
            2,
            region_x=0.0,
            region_y=1.0,
            region_width=2.0,
            region_height=2.0,
            stage_x=8.0,
            stage_y=25.0,
        ),
    ]

    assert merger.calculate_canvas_size() == (-9.0, -6.0, -24.0, -14.0)


def test_camera_mirror_is_corrected_along_x():
    image = np.array([[1, 2], [3, 4]], dtype=np.uint8)
    assert np.array_equal(
        orient_camera_image(image, 0.0),
        np.array([[2, 1], [4, 3]], dtype=np.uint8),
    )


def test_first_overlap_mode_tracks_occupancy(tmp_path):
    calibration = _calibration(tmp_path, 1)
    Image.fromarray(np.full((2, 2, 3), 127, dtype=np.uint8)).save(
        calibration.image_file
    )
    merger = TissueImageMerger(str(tmp_path), use_gpu=False)
    merger.calibrations = [calibration]

    merged = merger.merge_images(
        output_resolution=1.0,
        overlap_handling="first",
        apply_rotation=False,
    )

    assert merged.shape == (2, 2, 3)
    assert merged.dtype == np.uint8
