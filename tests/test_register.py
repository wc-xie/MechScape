"""Stage 3 — coordinate registration."""

import numpy as np
import pytest
from spatialdata.transformations import get_transformation

from mechscape import COORD_REGISTERED
from mechscape.science.registration.landmark import fit_affine, landmark_residuals
from mechscape.application.registration import register
from mechscape.science.registration.tps import ThinPlateSpline
from mechscape.io.store import IMAGE_KEY, MechStore
from mechscape.models.config import RegisterConfig
from mechscape.migrate import migrate_layer

from .conftest import requires_sample


def test_tps_roundtrip():
    rng = np.random.default_rng(0)
    src = rng.uniform(0, 100, (8, 2))
    shift = np.array([12.0, -7.0])
    dst = src + shift + rng.normal(0, 0.01, src.shape)
    tps = ThinPlateSpline(src, dst, smoothing=0.0)
    assert np.allclose(tps(src), dst, atol=0.05)
    assert np.allclose(tps.inverse()(tps(src)), src, atol=0.1)


def test_tps_preserves_affine_at_whole_slide_coordinates():
    rng = np.random.default_rng(412)
    src = rng.uniform(0, 24000, (8, 2)) + [5000, 18000]
    queries = rng.uniform(0, 24000, (1000, 2)) + [5000, 18000]
    matrix = np.array([[0.98, -0.17], [0.17, 0.98]])
    dst = src @ matrix.T + [73, -51]
    warp = ThinPlateSpline(src, dst)
    expected = queries @ matrix.T + [73, -51]
    np.testing.assert_allclose(warp(queries), expected, rtol=0, atol=1e-8)
    np.testing.assert_allclose(ThinPlateSpline.from_dict(warp.to_dict())(queries), expected, rtol=0, atol=1e-8)
    np.testing.assert_allclose(warp.affine_part[:2, :2], matrix, rtol=0, atol=1e-10)


def test_tps_normalization_preserves_smoothing_units():
    from scipy.interpolate import RBFInterpolator
    rng = np.random.default_rng(52)
    src = rng.uniform(0, 400, (12, 2)) + [10000, 20000]
    dst = src + rng.normal(0, 20, src.shape)
    queries = rng.uniform(0, 400, (40, 2)) + [10000, 20000]
    expected = RBFInterpolator(src, dst, kernel="thin_plate_spline", smoothing=100)(queries)
    warp = ThinPlateSpline(src, dst, smoothing=100)
    np.testing.assert_allclose(warp(queries), expected, rtol=0, atol=1e-7)
    from mechscape.science.registration.tps import _kernel
    from scipy.spatial.distance import cdist
    raw_basis = np.c_[_kernel(cdist(queries, src)), np.ones(len(queries)), queries]
    np.testing.assert_allclose(raw_basis @ warp.params, expected, rtol=0, atol=1e-7)


def test_old_tps_records_keep_original_numerical_mapping():
    rng = np.random.default_rng(77)
    src = rng.uniform(0, 25000, (8, 2))
    record = {"src": src.tolist(), "dst": (src + [73, -51]).tolist(), "smoothing": 0}
    legacy = ThinPlateSpline(src, src + [73, -51], solver_version="legacy-v1")
    restored = ThinPlateSpline.from_dict(record)
    queries = rng.uniform(0, 25000, (30, 2))
    np.testing.assert_array_equal(restored(queries), legacy(queries))
    assert restored.to_dict()["solver_version"] == "legacy-v1"


def test_fit_affine_recovers_translation():
    src = np.array([[0.0, 0.0], [10.0, 0.0], [0.0, 10.0], [5.0, 8.0]])
    dst = src + np.array([3.0, -4.0])
    m = fit_affine(src, dst, model="affine")
    assert np.allclose(m[:2, 2], [3.0, -4.0], atol=1e-9)
    assert landmark_residuals(m, src, dst)["rms_error"] < 1e-9


def test_fit_affine_rejects_collinear_landmarks():
    src = np.array([[0.0, 0.0], [5.0, 5.0], [10.0, 10.0]])
    dst = src + np.array([3.0, -4.0])
    with pytest.raises(ValueError, match="degenerate geometry"):
        fit_affine(src, dst, model="affine")


@requires_sample
def test_register_landmark_reproduces_legacy_shift(tmp_path):
    """The legacy interactive registration shifted the image origin by a fixed
    translation; synthesised landmarks with that shift must recover it."""
    yaml_path = (
        tmp_path.parent  # unused; real path via conftest sample
    )
    from .conftest import SAMPLE_YAML

    store = migrate_layer(SAMPLE_YAML, tmp_path / "s.mscape.zarr", overwrite=True)
    su = store.manifest["stage_um"]
    upp, ox, oy = su["um_per_pixel"], su["origin_x_um"], su["origin_y_um"]

    shift = np.array([5117.4527, -4243.5237])
    img_px = np.array([[100.0, 200.0], [1200.0, 300.0], [400.0, 1500.0], [900.0, 1900.0]])
    true_um = img_px * upp + [ox, oy]
    site_um = true_um + shift

    m = register(
        store,
        RegisterConfig(
            method="landmark_affine",
            image_landmarks_px=[tuple(p) for p in img_px],
            site_landmarks_um=[tuple(p) for p in site_um],
        ),
        force=True,
    )
    assert m["rms_error"] < 1e-6

    reg = get_transformation(store.sdata.images[IMAGE_KEY], to_coordinate_system=COORD_REGISTERED)
    aff = reg.to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
    recovered = (aff @ np.r_[img_px[0], 1.0])[:2] - true_um[0]
    assert np.allclose(recovered, shift, atol=1e-2)

    # reopen: registration record persisted
    re = MechStore.open(tmp_path / "s.mscape.zarr")
    assert re.manifest["registration"]["method"] == "landmark_affine"
    assert COORD_REGISTERED in get_transformation(re.sdata.images[IMAGE_KEY], get_all=True)
