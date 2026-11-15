"""Automatic cross-modality registration algorithm tests."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import ndimage
from skimage import draw

import mechscape.science.registration.auto_registration as auto_registration
from mechscape.science.registration.auto_registration import (
    _grayscale,
    _metric_improvement,
    _run_affine,
    provider_catalog,
    registration_metrics,
    tissue_mask,
)


def _synthetic_pair() -> tuple[np.ndarray, np.ndarray]:
    height, width = 320, 400
    fixed = np.ones((height, width, 3), dtype=np.float32)
    objects = [
        (95, 115, 55, 80, (0.35, 0.14, 0.25)),
        (220, 260, 62, 92, (0.20, 0.52, 0.31)),
        (75, 305, 25, 32, (0.62, 0.21, 0.16)),
    ]
    for cy, cx, ry, rx, value in objects:
        rr, cc = draw.ellipse(cy, cx, ry, rx, shape=(height, width))
        fixed[rr, cc] = value
        texture = 0.025 * np.sin(cc / 7.0) + 0.02 * np.cos(rr / 9.0)
        fixed[rr, cc] = np.clip(fixed[rr, cc] + texture[:, None], 0, 1)
    moving = ndimage.shift(fixed, (7, -11, 0), order=1, cval=1.0)
    # Modality-specific color response: geometry is shared, intensities are not.
    moving = np.clip(moving[..., [2, 0, 1]] ** np.array([0.8, 1.25, 1.1]), 0, 1)
    return fixed, moving


def test_provider_is_discoverable() -> None:
    provider = next(item for item in provider_catalog() if item["id"] == "transmodality_mi_v1")
    assert provider["name"] == "Automatic — BF to microscopy"


def test_tissue_mask_ignores_white_background_and_black_artifact() -> None:
    image = np.ones((180, 220, 3), dtype=np.float32)
    image[35:145, 45:185] = (0.55, 0.25, 0.35)
    image[70:105, 5:35] = 0.0
    mask = tissue_mask(image)
    assert mask[90, 110]
    assert not mask[10, 10]
    assert not mask[85, 15]


def test_mutual_information_affine_improves_shifted_cross_modality_pair() -> None:
    pytest.importorskip("SimpleITK")
    fixed, moving = _synthetic_pair()
    fixed_mask, moving_mask = tissue_mask(fixed), tissue_mask(moving)
    fixed_gray, moving_gray = _grayscale(fixed), _grayscale(moving)
    before = registration_metrics(fixed_gray, moving_gray, fixed_mask, moving_mask)
    _, moving_to_fixed, aligned, aligned_mask = _run_affine(
        fixed_gray,
        moving_gray,
        fixed_mask,
        moving_mask,
        progress=lambda *_: None,
        cancelled=lambda: False,
    )
    after = registration_metrics(fixed_gray, aligned, fixed_mask, aligned_mask)
    accepted, warnings = _metric_improvement(before, after)
    assert accepted, warnings
    assert after["symmetric_edge_distance_px"] < before["symmetric_edge_distance_px"]
    assert abs(moving_to_fixed[0, 2] - 11) < 3
    assert abs(moving_to_fixed[1, 2] + 7) < 3


def test_near_aligned_pair_uses_stable_fine_refinement() -> None:
    pytest.importorskip("SimpleITK")
    fixed, _ = _synthetic_pair()
    # A small residual offset keeps mask Dice above the fine-mode threshold.
    moving = ndimage.shift(fixed[..., [2, 0, 1]], (2, -3, 0), order=1, cval=1.0)
    fixed_mask, moving_mask = tissue_mask(fixed), tissue_mask(moving)
    fixed_gray, moving_gray = _grayscale(fixed), _grayscale(moving)
    before = registration_metrics(fixed_gray, moving_gray, fixed_mask, moving_mask)

    _, moving_to_fixed, aligned, aligned_mask = _run_affine(
        fixed_gray,
        moving_gray,
        fixed_mask,
        moving_mask,
        progress=lambda *_: None,
        cancelled=lambda: False,
        fine_mode=True,
    )
    after = registration_metrics(fixed_gray, aligned, fixed_mask, aligned_mask)

    assert before["tissue_dice"] >= 0.90
    assert after["normalized_mutual_information"] >= before["normalized_mutual_information"]
    assert abs(moving_to_fixed[0, 2] - 3) < 2
    assert abs(moving_to_fixed[1, 2] + 2) < 2


def test_high_dice_does_not_override_catastrophic_edge_regression() -> None:
    before = {
        "normalized_mutual_information": 1.01,
        "tissue_dice": 0.96,
        "symmetric_edge_distance_px": 15.0,
    }
    after = {
        "normalized_mutual_information": 1.012,
        "tissue_dice": 0.95,
        "symmetric_edge_distance_px": 44.0,
    }

    accepted, warnings = _metric_improvement(before, after)

    assert not accepted
    assert any("regressed" in warning for warning in warnings)


def test_provider_returns_normal_no_change_result_when_alignment_is_already_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image = np.full((96, 128, 3), 245, dtype=np.uint8)
    image[18:80, 22:108] = (142, 72, 112)
    mask = tissue_mask(image)
    gray = _grayscale(image)
    overview = auto_registration._Overview(
        rgb=image,
        pixel_to_world=np.eye(3),
        full_width=image.shape[1],
        full_height=image.shape[0],
    )

    class FakeSpatialData:
        images = {"tissue": object()}

    class FakeStore:
        sdata = FakeSpatialData()

    layer = {
        "id": "close-layer",
        "registered": True,
        "registration_revision": 3,
        "registration": {"affine": np.eye(3).tolist(), "stale": False},
        "source_signature": {"size": 123},
    }
    monkeypatch.setattr(auto_registration, "_tissue_overview", lambda _store: overview)
    monkeypatch.setattr(auto_registration, "target_revision", lambda _store: "tissue-rev")
    monkeypatch.setattr(
        "mechscape.io.microscopy.registration_overview",
        lambda _layer, max_dimension, store=None: (image, np.eye(3)),
    )
    monkeypatch.setattr(
        auto_registration,
        "_run_affine",
        lambda *_args, **_kwargs: (object(), np.eye(3), gray, mask),
    )

    candidate = auto_registration.get_provider("transmodality_mi_v1").run(
        FakeStore(), layer, progress=lambda *_: None, cancelled=lambda: False
    )

    assert candidate["outcome"] == "no_change"
    assert candidate["recommended_variant"] == "current"
    assert candidate["variants"] == {}
    assert candidate["initial_registration_revision"] == 3
    assert "retained" in candidate["warnings"][0]
