"""Automatic cross-modality registration providers for the desktop app.

The built-in provider deliberately works on bounded pyramid overviews.  It
never asks a whole-slide reader for level zero, and it returns a candidate
transform without mutating the project.  The server applies a candidate only
after an explicit confirmation from the client.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Protocol

import numpy as np
from scipy import ndimage
from skimage import color, morphology, transform

from mechscape.science.registration.tps import ThinPlateSpline


PROVIDER_ID = "transmodality_mi_v1"
ALGORITHM_VERSION = "1.1.0"
# A 1024-pixel working level is sufficient for the guarded residual refinement
# while leaving headroom for the open SpatialData project, SVS decoder, and
# SimpleITK optimizer in the packaged desktop sidecar.  Tile rendering remains
# full-resolution; this bound applies only to registration optimization.
MAX_OVERVIEW_DIMENSION = 1024

ProgressCallback = Callable[[str, float, str], None]
CancelCallback = Callable[[], bool]


class RegistrationCancelled(RuntimeError):
    """Raised cooperatively when the user cancels an automatic run."""


class ProviderUnavailable(RuntimeError):
    """Raised when an optional native registration dependency is unavailable."""


class AutoRegistrationProvider(Protocol):
    """Small provider contract used by the desktop registration registry."""

    provider_id: str
    display_name: str
    description: str

    def available(self) -> tuple[bool, str]: ...

    def run(
        self,
        store: Any,
        layer: dict[str, Any],
        *,
        progress: ProgressCallback,
        cancelled: CancelCallback,
    ) -> dict[str, Any]: ...


_PROVIDERS: dict[str, AutoRegistrationProvider] = {}


def register_provider(provider: AutoRegistrationProvider) -> None:
    _PROVIDERS[provider.provider_id] = provider


def get_provider(provider_id: str) -> AutoRegistrationProvider:
    try:
        return _PROVIDERS[provider_id]
    except KeyError as exc:
        raise LookupError(f"No automatic registration provider named {provider_id!r}") from exc


def provider_catalog() -> list[dict[str, Any]]:
    result = []
    for provider in _PROVIDERS.values():
        available, reason = provider.available()
        result.append(
            {
                "id": provider.provider_id,
                "name": provider.display_name,
                "description": provider.description,
                "available": available,
                "unavailable_reason": reason,
            }
        )
    return result


def _simpleitk():
    try:
        import SimpleITK as sitk
    except ImportError as exc:  # pragma: no cover - depends on packaged runtime
        raise ProviderUnavailable(
            "Automatic BF–microscopy registration is unavailable because the "
            "SimpleITK runtime was not packaged. Rebuild the MechScape sidecar "
            "with the registration dependency installed."
        ) from exc
    return sitk


def _check_cancelled(cancelled: CancelCallback) -> None:
    if cancelled():
        raise RegistrationCancelled("Automatic registration was cancelled")


def _homogeneous(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=float)
    return (np.asarray(matrix, dtype=float) @ np.c_[pts, np.ones(len(pts))].T).T[:, :2]


def _resize_image(array: np.ndarray, max_dimension: int) -> tuple[np.ndarray, np.ndarray]:
    """Resize an overview and return old-pixel coordinates per new pixel."""
    image = np.asarray(array)
    height, width = image.shape[:2]
    factor = min(1.0, float(max_dimension) / max(height, width))
    new_height = max(8, int(round(height * factor)))
    new_width = max(8, int(round(width * factor)))
    if (new_height, new_width) == (height, width):
        resized = image
    elif image.dtype == np.uint8 and (
        image.ndim == 2 or (image.ndim == 3 and image.shape[-1] in (1, 3, 4))
    ):
        # Pillow keeps byte microscopy overviews byte-sized.  skimage.resize
        # promotes the image and briefly retains several float64 work arrays,
        # which can add hundreds of MB at a 2k registration level.
        from PIL import Image

        source = image[..., 0] if image.ndim == 3 and image.shape[-1] == 1 else image
        resized = np.asarray(
            Image.fromarray(source).resize(
                (new_width, new_height), resample=Image.Resampling.LANCZOS
            )
        ).copy()
        if image.ndim == 3 and image.shape[-1] == 1:
            resized = resized[..., None]
    else:
        resized = transform.resize(
            image,
            (new_height, new_width) + image.shape[2:],
            order=1,
            preserve_range=True,
            anti_aliasing=True,
        ).astype(image.dtype, copy=False)
    new_to_old = np.array(
        [[width / new_width, 0.0, 0.0], [0.0, height / new_height, 0.0], [0.0, 0.0, 1.0]],
        dtype=float,
    )
    return resized, new_to_old


def _rgb_float(array: np.ndarray) -> np.ndarray:
    image = np.asarray(array)
    if image.ndim == 2:
        image = np.repeat(image[..., None], 3, axis=-1)
    elif image.ndim == 3 and image.shape[-1] == 1:
        image = np.repeat(image, 3, axis=-1)
    elif image.ndim == 3 and image.shape[-1] > 3:
        image = image[..., :3]
    if image.ndim != 3 or image.shape[-1] != 3:
        raise ValueError(f"Registration needs a 2-D intensity or RGB image, got {image.shape}")
    data = image.astype(np.float32, copy=False)
    finite = data[np.isfinite(data)]
    if not finite.size:
        return np.zeros_like(data, dtype=np.float32)
    lo, hi = np.percentile(finite, [0.2, 99.8])
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        lo, hi = float(np.min(finite)), float(np.max(finite))
    return np.clip((data - lo) / max(hi - lo, 1e-6), 0.0, 1.0)


def _grayscale(array: np.ndarray) -> np.ndarray:
    image = np.asarray(array)
    if image.dtype == np.uint8:
        if image.ndim == 2:
            gray = image.astype(np.float32) / 255.0
        else:
            channels = image[..., :3].astype(np.float32)
            gray = (
                channels[..., 0] * np.float32(0.2125)
                + channels[..., 1] * np.float32(0.7154)
                + channels[..., 2] * np.float32(0.0721)
            ) / np.float32(255.0)
    else:
        rgb = _rgb_float(image)
        gray = color.rgb2gray(rgb).astype(np.float32)
    p2, p98 = np.percentile(gray[np.isfinite(gray)], [2, 98])
    return np.clip((gray - p2) / max(p98 - p2, 1e-6), 0.0, 1.0).astype(np.float32)


def tissue_mask(array: np.ndarray) -> np.ndarray:
    """Conservative stain-independent tissue mask for BF and RGB histology."""
    image = np.asarray(array)
    if image.dtype == np.uint8:
        if image.ndim == 2:
            gray = image.astype(np.float32) / 255.0
            saturation = np.zeros(image.shape, dtype=np.uint8)
        else:
            channels = image[..., :3]
            channels_float = channels.astype(np.float32)
            gray = (
                channels_float[..., 0] * np.float32(0.2125)
                + channels_float[..., 1] * np.float32(0.7154)
                + channels_float[..., 2] * np.float32(0.0721)
            ) / np.float32(255.0)
            saturation = np.max(channels, axis=-1) - np.min(channels, axis=-1)
        saturated = saturation > 9  # 0.035 on an 8-bit scale
    else:
        rgb = _rgb_float(image)
        gray = color.rgb2gray(rgb).astype(np.float32)
        saturated = (np.max(rgb, axis=-1) - np.min(rgb, axis=-1)) > 0.035
    finite = gray[np.isfinite(gray)]
    background = float(np.percentile(finite, 95)) if finite.size else 1.0
    lower = float(np.percentile(finite, 20)) if finite.size else 0.0
    contrast = max(0.025, min(0.12, (background - lower) * 0.15))
    mask = (
        (gray > 0.025)
        & (gray < 0.985)
        & (saturated | (gray < background - contrast))
    )
    radius = max(1, int(round(max(mask.shape) / 700)))
    footprint = morphology.disk(radius)
    mask = morphology.binary_opening(mask, footprint)
    mask = morphology.binary_closing(mask, morphology.disk(max(1, radius * 2)))
    mask = ndimage.binary_fill_holes(mask)
    mask = morphology.remove_small_objects(mask, max(64, mask.size // 5000))
    # Retain all substantial components.  Serial sections can contain several
    # disconnected fragments, so keeping only the largest component is unsafe.
    labels, count = ndimage.label(mask)
    if count:
        sizes = np.bincount(labels.ravel())
        keep = sizes >= max(64, int(sizes[1:].max(initial=0) * 0.015))
        keep[0] = False
        mask = keep[labels]
    return np.asarray(mask, dtype=bool)


def _warp_to_fixed(
    moving: np.ndarray,
    moving_pixel_to_world: np.ndarray,
    fixed_pixel_to_world: np.ndarray,
    output_shape: tuple[int, int],
    *,
    order: int,
    fill: float,
) -> np.ndarray:
    """Sample moving overview into the fixed overview pixel frame."""
    fixed_to_moving = np.linalg.inv(moving_pixel_to_world) @ fixed_pixel_to_world
    source = np.asarray(moving)
    if source.dtype == np.uint8 and (
        source.ndim == 2 or (source.ndim == 3 and source.shape[-1] in (1, 3, 4))
    ):
        from PIL import Image

        squeezed = source[..., 0] if source.ndim == 3 and source.shape[-1] == 1 else source
        channels = 1 if squeezed.ndim == 2 else squeezed.shape[-1]
        # Image.transform expects the inverse (output -> input) affine, which
        # is exactly the matrix computed above.
        coefficients = tuple(float(value) for value in fixed_to_moving[:2, :].ravel())
        if fill == 1.0:
            fill_value = 255
        else:
            fill_value = int(np.clip(round(fill), 0, 255))
        fill_color: int | tuple[int, ...] = (
            fill_value if channels == 1 else tuple([fill_value] * channels)
        )
        resampled = Image.fromarray(squeezed).transform(
            (int(output_shape[1]), int(output_shape[0])),
            Image.Transform.AFFINE,
            coefficients,
            resample=Image.Resampling.NEAREST if order == 0 else Image.Resampling.BILINEAR,
            fillcolor=fill_color,
        )
        result = np.asarray(resampled).copy()
        return result[..., None] if source.ndim == 3 and source.shape[-1] == 1 else result
    inverse_map = transform.AffineTransform(matrix=fixed_to_moving)
    return transform.warp(
        moving,
        inverse_map=inverse_map,
        output_shape=output_shape,
        order=order,
        mode="constant",
        cval=fill,
        preserve_range=True,
    )


def normalized_mutual_information(
    fixed: np.ndarray, moving: np.ndarray, mask: np.ndarray, bins: int = 64
) -> float:
    selected = np.asarray(mask, dtype=bool) & np.isfinite(fixed) & np.isfinite(moving)
    if int(selected.sum()) < 128:
        return 0.0
    left = np.asarray(fixed[selected], dtype=float)
    right = np.asarray(moving[selected], dtype=float)
    histogram, _, _ = np.histogram2d(left, right, bins=bins, range=((0, 1), (0, 1)))
    total = histogram.sum()
    if total <= 0:
        return 0.0
    joint = histogram / total
    px = joint.sum(axis=1)
    py = joint.sum(axis=0)
    hx = -float(np.sum(px[px > 0] * np.log(px[px > 0])))
    hy = -float(np.sum(py[py > 0] * np.log(py[py > 0])))
    hxy = -float(np.sum(joint[joint > 0] * np.log(joint[joint > 0])))
    return float((hx + hy) / max(hxy, 1e-12))


def registration_metrics(
    fixed: np.ndarray,
    moving: np.ndarray,
    fixed_mask: np.ndarray,
    moving_mask: np.ndarray,
) -> dict[str, float]:
    fixed_mask = np.asarray(fixed_mask, dtype=bool)
    moving_mask = np.asarray(moving_mask, dtype=bool)
    overlap = fixed_mask & moving_mask
    union = fixed_mask | moving_mask
    dice = 2.0 * float(overlap.sum()) / max(float(fixed_mask.sum() + moving_mask.sum()), 1.0)
    fixed_edge = fixed_mask ^ morphology.binary_erosion(fixed_mask, morphology.disk(1))
    moving_edge = moving_mask ^ morphology.binary_erosion(moving_mask, morphology.disk(1))
    if fixed_edge.any() and moving_edge.any():
        moving_distance = ndimage.distance_transform_edt(~moving_edge)
        fixed_distance = ndimage.distance_transform_edt(~fixed_edge)
        edge_distance = 0.5 * (
            float(np.mean(moving_distance[fixed_edge]))
            + float(np.mean(fixed_distance[moving_edge]))
        )
    else:
        edge_distance = float(math.hypot(*fixed_mask.shape))
    return {
        # Include the tissue boundary and adjacent background.  Restricting MI
        # to tissue intersection alone makes a shifted, nearly uniform tissue
        # region look deceptively perfect.
        "normalized_mutual_information": normalized_mutual_information(fixed, moving, union),
        "tissue_dice": float(dice),
        "symmetric_edge_distance_px": float(edge_distance),
        "overlap_fraction": float(overlap.sum() / max(min(fixed_mask.sum(), moving_mask.sum()), 1)),
        "union_fraction": float(union.mean()),
    }


def _metric_improvement(before: dict[str, float], after: dict[str, float]) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    before_nmi = max(float(before["normalized_mutual_information"]), 1e-9)
    before_edge = max(float(before["symmetric_edge_distance_px"]), 1e-9)
    nmi_gain = (float(after["normalized_mutual_information"]) - before_nmi) / before_nmi
    edge_gain = (before_edge - float(after["symmetric_edge_distance_px"])) / before_edge
    dice_loss = float(before["tissue_dice"]) - float(after["tissue_dice"])
    dice_gain = float(after["tissue_dice"]) - float(before["tissue_dice"])
    # Cross-stain tissue boundaries are imperfect and BF acquisitions can
    # contain large optical occluders.  MI is the primary signal; Dice/edge are
    # independent safeguards rather than hard requirements when overlap is
    # already strong.
    improved = nmi_gain >= 0.001 or edge_gain >= 0.05 or dice_gain >= 0.005
    # High mask Dice must not excuse a catastrophic boundary regression.  The
    # support masks intentionally tolerate serial-section differences and can
    # remain high even after an optimizer has visibly drifted.  A generous
    # 50% edge tolerance still accommodates ordinary BF/stain boundary
    # mismatch. A larger boundary change is accepted only with a substantial
    # MI gain and less than 1% Dice loss; this preserves useful serial-section
    # refinement while blocking large jumps that chase a tiny MI gain.
    edge_safe = edge_gain >= -0.50 or (nmi_gain >= 0.005 and dice_loss <= 0.01)
    safe = nmi_gain >= -0.03 and edge_safe and dice_loss <= 0.03
    if not improved:
        warnings.append("The candidate did not improve mutual information or tissue agreement.")
    if not safe:
        warnings.append("An independent quality metric regressed beyond its safety tolerance.")
    return bool(improved and safe), warnings


def _sitk_image(array: np.ndarray, *, mask: bool = False):
    sitk = _simpleitk()
    image = sitk.GetImageFromArray(np.asarray(array, dtype=np.uint8 if mask else np.float32))
    image.SetSpacing((1.0, 1.0))
    return image


def _transform_matrix(transform_object: Any) -> np.ndarray:
    origin = np.asarray(transform_object.TransformPoint((0.0, 0.0)), dtype=float)
    x = np.asarray(transform_object.TransformPoint((1.0, 0.0)), dtype=float) - origin
    y = np.asarray(transform_object.TransformPoint((0.0, 1.0)), dtype=float) - origin
    return np.array([[x[0], y[0], origin[0]], [x[1], y[1], origin[1]], [0.0, 0.0, 1.0]])


def _run_affine(
    fixed: np.ndarray,
    moving: np.ndarray,
    fixed_mask: np.ndarray,
    moving_mask: np.ndarray,
    *,
    progress: ProgressCallback,
    cancelled: CancelCallback,
    fine_mode: bool = False,
) -> tuple[Any, np.ndarray, np.ndarray, np.ndarray]:
    sitk = _simpleitk()
    # Once the coarse alignment is already strong, a free six-parameter
    # affine with a large first step is unnecessarily unstable: stochastic MI
    # can trade a tiny intensity gain for visible shear or scale jitter.  Use
    # a higher-sampling, lower-step similarity refinement for the explicit
    # fallback pass.  The provider first tries the ordinary affine and invokes
    # this mode only if a close starting alignment rejects that result.
    fixed_image = _sitk_image(fixed)
    moving_image = _sitk_image(moving)
    registration = sitk.ImageRegistrationMethod()
    registration.SetMetricAsMattesMutualInformation(numberOfHistogramBins=50)
    registration.SetMetricFixedMask(_sitk_image(fixed_mask, mask=True))
    registration.SetMetricMovingMask(_sitk_image(moving_mask, mask=True))
    registration.SetMetricSamplingStrategy(registration.RANDOM)
    registration.SetMetricSamplingPercentage(0.50 if fine_mode else 0.20, 1729)
    registration.SetInterpolator(sitk.sitkLinear)
    iterations = 140 if fine_mode else 180
    registration.SetOptimizerAsRegularStepGradientDescent(
        learningRate=0.30 if fine_mode else 1.0,
        minStep=0.0005 if fine_mode else 0.001,
        numberOfIterations=iterations,
        relaxationFactor=0.5,
        gradientMagnitudeTolerance=1e-6,
    )
    registration.SetOptimizerScalesFromPhysicalShift()
    registration.SetShrinkFactorsPerLevel([4, 2, 1])
    registration.SetSmoothingSigmasPerLevel([2.0, 1.0, 0.0])
    registration.SmoothingSigmasAreSpecifiedInPhysicalUnitsOff()
    initial = sitk.Similarity2DTransform() if fine_mode else sitk.AffineTransform(2)
    initial.SetCenter(((fixed.shape[1] - 1) / 2.0, (fixed.shape[0] - 1) / 2.0))
    registration.SetInitialTransform(initial, inPlace=False)

    def iteration() -> None:
        if cancelled():
            registration.StopRegistration()
            return
        iteration_index = int(registration.GetOptimizerIteration())
        progress(
            "affine",
            min(0.64, 0.22 + iteration_index / float(iterations) * 0.42),
            (
                f"Fine-tuning stable similarity · iteration {iteration_index}"
                if fine_mode
                else f"Refining global affine · iteration {iteration_index}"
            ),
        )

    registration.AddCommand(sitk.sitkIterationEvent, iteration)
    output = registration.Execute(fixed_image, moving_image)
    _check_cancelled(cancelled)
    fixed_to_moving = _transform_matrix(output)
    moving_to_fixed = np.linalg.inv(fixed_to_moving)
    resampled = sitk.GetArrayFromImage(
        sitk.Resample(moving_image, fixed_image, output, sitk.sitkLinear, 1.0, sitk.sitkFloat32)
    )
    resampled_mask = sitk.GetArrayFromImage(
        sitk.Resample(
            _sitk_image(moving_mask, mask=True),
            fixed_image,
            output,
            sitk.sitkNearestNeighbor,
            0,
            sitk.sitkUInt8,
        )
    ).astype(bool)
    return output, moving_to_fixed, np.asarray(resampled, dtype=np.float32), resampled_mask


def _run_bspline(
    fixed: np.ndarray,
    moving_affine: np.ndarray,
    fixed_mask: np.ndarray,
    moving_mask_affine: np.ndarray,
    *,
    progress: ProgressCallback,
    cancelled: CancelCallback,
) -> tuple[Any, np.ndarray, np.ndarray]:
    sitk = _simpleitk()
    fixed_image = _sitk_image(fixed)
    moving_image = _sitk_image(moving_affine)
    mesh = [max(2, min(7, int(round(size / 320)))) for size in (fixed.shape[1], fixed.shape[0])]
    initial = sitk.BSplineTransformInitializer(fixed_image, mesh, order=3)
    registration = sitk.ImageRegistrationMethod()
    registration.SetMetricAsMattesMutualInformation(numberOfHistogramBins=40)
    registration.SetMetricFixedMask(_sitk_image(fixed_mask, mask=True))
    registration.SetMetricMovingMask(_sitk_image(moving_mask_affine, mask=True))
    registration.SetMetricSamplingStrategy(registration.RANDOM)
    registration.SetMetricSamplingPercentage(0.16, 2718)
    registration.SetInterpolator(sitk.sitkLinear)
    registration.SetOptimizerAsLBFGSB(
        gradientConvergenceTolerance=1e-5,
        numberOfIterations=70,
        maximumNumberOfCorrections=5,
        maximumNumberOfFunctionEvaluations=500,
        costFunctionConvergenceFactor=1e7,
    )
    registration.SetShrinkFactorsPerLevel([2, 1])
    registration.SetSmoothingSigmasPerLevel([1.0, 0.0])
    registration.SmoothingSigmasAreSpecifiedInPhysicalUnitsOff()
    registration.SetInitialTransform(initial, inPlace=False)

    def iteration() -> None:
        if cancelled():
            registration.StopRegistration()
            return
        iteration_index = int(registration.GetOptimizerIteration())
        progress(
            "deformable",
            min(0.90, 0.66 + iteration_index / 70.0 * 0.24),
            f"Refining local deformation · iteration {iteration_index}",
        )

    registration.AddCommand(sitk.sitkIterationEvent, iteration)
    output = registration.Execute(fixed_image, moving_image)
    _check_cancelled(cancelled)
    resampled = sitk.GetArrayFromImage(
        sitk.Resample(moving_image, fixed_image, output, sitk.sitkLinear, 1.0, sitk.sitkFloat32)
    )
    resampled_mask = sitk.GetArrayFromImage(
        sitk.Resample(
            _sitk_image(moving_mask_affine, mask=True),
            fixed_image,
            output,
            sitk.sitkNearestNeighbor,
            0,
            sitk.sitkUInt8,
        )
    ).astype(bool)
    return output, np.asarray(resampled, dtype=np.float32), resampled_mask


def _affine_constraints(
    residual: np.ndarray,
    fixed_pixel_to_world: np.ndarray,
    shape: tuple[int, int],
) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    linear = np.asarray(residual[:2, :2], dtype=float)
    singular = np.linalg.svd(linear, compute_uv=False)
    rotation = math.degrees(math.atan2(linear[1, 0], linear[0, 0]))
    column_dot = abs(float(np.dot(linear[:, 0], linear[:, 1]))) / max(
        float(np.linalg.norm(linear[:, 0]) * np.linalg.norm(linear[:, 1])), 1e-12
    )
    translation_world = fixed_pixel_to_world[:2, :2] @ residual[:2, 2]
    corners = _homogeneous(
        np.array([[0, 0], [shape[1], 0], [shape[1], shape[0]], [0, shape[0]]], dtype=float),
        fixed_pixel_to_world,
    )
    diagonal = float(np.linalg.norm(corners.max(axis=0) - corners.min(axis=0)))
    if np.any(singular < 0.8) or np.any(singular > 1.25):
        warnings.append("Affine scale exceeded the safe 0.8–1.25 range.")
    if abs(rotation) > 15.0:
        warnings.append("Affine rotation exceeded the safe ±15° range.")
    if column_dot > 0.20:
        warnings.append("Affine shear exceeded the safe range.")
    if float(np.linalg.norm(translation_world)) > diagonal * 0.15:
        warnings.append("Affine translation exceeded 15% of the tissue diagonal.")
    return not warnings, warnings


def _control_points(
    fixed_mask: np.ndarray,
    fixed_to_baseline: Any,
    affine_fixed_to_baseline: np.ndarray,
    baseline_pixel_to_source: np.ndarray,
    fixed_pixel_to_world: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sample a B-spline field into source-pixel -> world TPS pairs."""
    height, width = fixed_mask.shape
    ys, xs = np.nonzero(fixed_mask)
    if not len(xs):
        raise ValueError("No tissue-supported pixels are available for deformation controls")
    x0, x1 = float(np.percentile(xs, 1)), float(np.percentile(xs, 99))
    y0, y1 = float(np.percentile(ys, 1)), float(np.percentile(ys, 99))
    candidates: list[tuple[float, float]] = []
    for grid_size in (8, 10, 12):
        candidates = []
        for y in np.linspace(y0, y1, grid_size):
            for x in np.linspace(x0, x1, grid_size):
                iy, ix = int(round(y)), int(round(x))
                if 0 <= iy < height and 0 <= ix < width and fixed_mask[iy, ix]:
                    candidates.append((x, y))
        if len(candidates) >= 16:
            break
    if len(candidates) < 16:
        order = np.linspace(0, len(xs) - 1, min(32, len(xs)), dtype=int)
        candidates = [(float(xs[index]), float(ys[index])) for index in order]
    if len(candidates) > 64:
        indices = np.linspace(0, len(candidates) - 1, 64, dtype=int)
        candidates = [candidates[index] for index in indices]

    fixed_points = np.asarray(candidates, dtype=float)
    # B-spline output maps fixed coordinates to the affine-resampled moving
    # image.  The affine transform then maps those coordinates into the
    # baseline moving image.
    affine_image_points = np.asarray(
        [fixed_to_baseline.TransformPoint(tuple(point)) for point in fixed_points], dtype=float
    )
    baseline_points = _homogeneous(affine_image_points, affine_fixed_to_baseline)
    source_points = _homogeneous(baseline_points, baseline_pixel_to_source)
    target_world = _homogeneous(fixed_points, fixed_pixel_to_world)
    return source_points, target_world, fixed_points


def _validate_tps(
    source: np.ndarray,
    target: np.ndarray,
    affine: np.ndarray,
    tissue_diagonal: float,
) -> tuple[ThinPlateSpline, dict[str, float], list[str]]:
    # World coordinates are large relative to source pixels; a small smoothing
    # term stabilizes the browser's matching TPS solve without blurring the
    # optimized displacement field.
    tps = ThinPlateSpline(source, target, smoothing=1e-3)
    sample = source
    mapped = tps(sample)
    approximation = np.linalg.norm(mapped - target, axis=1)
    affine_mapped = _homogeneous(sample, affine)
    displacement = np.linalg.norm(mapped - affine_mapped, axis=1)
    base_det = float(np.linalg.det(np.asarray(affine)[:2, :2]))
    ratios: list[float] = []
    eps = max(1.0, float(np.ptp(source[:, 0]) + np.ptp(source[:, 1])) / 4000.0)
    for point in sample:
        px = tps(np.array([[point[0] + eps, point[1]], [point[0] - eps, point[1]]]))
        py = tps(np.array([[point[0], point[1] + eps], [point[0], point[1] - eps]]))
        jacobian = np.array([(px[0] - px[1]) / (2 * eps), (py[0] - py[1]) / (2 * eps)]).T
        ratios.append(float(np.linalg.det(jacobian) / max(abs(base_det), 1e-12) * np.sign(base_det)))
    stats = {
        "control_points": float(len(source)),
        "tps_rms_approximation_um": float(np.sqrt(np.mean(approximation**2))),
        "tps_max_approximation_um": float(np.max(approximation)),
        "max_displacement_um": float(np.max(displacement)),
        "jacobian_ratio_min": float(np.min(ratios)),
        "jacobian_ratio_max": float(np.max(ratios)),
        "jacobian_ratio_mean": float(np.mean(ratios)),
    }
    warnings: list[str] = []
    if stats["jacobian_ratio_min"] < 0.25 or stats["jacobian_ratio_max"] > 4.0:
        warnings.append("The deformable transform failed the fold/stretch Jacobian check.")
    if stats["max_displacement_um"] > tissue_diagonal * 0.10:
        warnings.append("The deformable displacement exceeded 10% of the tissue diagonal.")
    return tps, stats, warnings


def target_revision(store: Any) -> str:
    """Compact compare-and-swap revision for the BF target image."""
    from spatialdata.transformations import get_transformation

    image = store.sdata.images["tissue"]
    full = image["scale0"]["image"] if hasattr(image, "keys") else image
    transformation = get_transformation(image, to_coordinate_system="stage_um")
    affine = transformation.to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
    payload = {
        "shape": list(np.asarray(full.shape, dtype=int)),
        "affine": np.asarray(affine, dtype=float).round(12).tolist(),
        "registration": store.manifest.get("registration"),
    }
    return hashlib.blake2b(
        json.dumps(payload, sort_keys=True, default=str).encode(), digest_size=12
    ).hexdigest()


@dataclass
class _Overview:
    rgb: np.ndarray
    pixel_to_world: np.ndarray
    full_width: int
    full_height: int


def _tissue_overview(store: Any) -> _Overview:
    from spatialdata.transformations import get_transformation

    image = store.sdata.images["tissue"]
    if hasattr(image, "keys"):
        keys = list(image.keys())
        node = image[keys[-1]]["image"]
        full = image["scale0"]["image"]
    else:
        node = image
        full = image
    data = np.asarray(getattr(node, "data", node))
    if data.ndim == 3:
        data = np.moveaxis(data, 0, -1)
    full_height, full_width = int(full.shape[-2]), int(full.shape[-1])
    old_height, old_width = data.shape[:2]
    resized, new_to_old = _resize_image(data, MAX_OVERVIEW_DIMENSION)
    overview_to_full = np.array(
        [[full_width / old_width, 0, 0], [0, full_height / old_height, 0], [0, 0, 1]],
        dtype=float,
    ) @ new_to_old
    transformation = get_transformation(image, to_coordinate_system="stage_um")
    full_to_world = transformation.to_affine_matrix(
        input_axes=("x", "y"), output_axes=("x", "y")
    )
    return _Overview(
        rgb=np.asarray(resized),
        pixel_to_world=np.asarray(full_to_world, dtype=float) @ overview_to_full,
        full_width=full_width,
        full_height=full_height,
    )


class TransmodalityMIProvider:
    provider_id = PROVIDER_ID
    display_name = "Automatic — BF to microscopy"
    description = "Tissue-masked mutual-information affine and deformable refinement"

    def available(self) -> tuple[bool, str]:
        try:
            _simpleitk()
        except ProviderUnavailable as exc:
            return False, str(exc)
        return True, ""

    def run(
        self,
        store: Any,
        layer: dict[str, Any],
        *,
        progress: ProgressCallback,
        cancelled: CancelCallback,
    ) -> dict[str, Any]:
        from mechscape.io.microscopy import registration_overview

        if "tissue" not in store.sdata.images:
            raise ValueError("Automatic registration needs a BF tissue image in this project")
        registration = layer.get("registration")
        if not layer.get("registered") or not isinstance(registration, dict):
            raise ValueError("Coarsely align this microscopy layer before running automatic registration")
        if registration.get("stale"):
            raise ValueError("The current microscopy registration is stale; re-register it first")
        current_affine = np.asarray(registration.get("affine"), dtype=float)
        if current_affine.shape != (3, 3) or not np.isfinite(current_affine).all():
            raise ValueError("The current microscopy registration has no valid affine transform")

        progress("prepare", 0.02, "Reading bounded BF and microscopy overviews")
        _check_cancelled(cancelled)
        fixed_overview = _tissue_overview(store)
        moving_rgb, overview_to_full = registration_overview(
            layer, max_dimension=MAX_OVERVIEW_DIMENSION, store=store
        )
        moving_pixel_to_world = current_affine @ overview_to_full
        fixed_rgb = fixed_overview.rgb
        fixed_shape = fixed_rgb.shape[:2]

        progress("prepare", 0.08, "Projecting the coarse microscopy alignment")
        baseline_rgb = _warp_to_fixed(
            moving_rgb,
            moving_pixel_to_world,
            fixed_overview.pixel_to_world,
            fixed_shape,
            order=1,
            fill=1.0,
        )
        moving_native_mask = tissue_mask(moving_rgb)
        baseline_mask = _warp_to_fixed(
            moving_native_mask.astype(np.uint8),
            moving_pixel_to_world,
            fixed_overview.pixel_to_world,
            fixed_shape,
            order=0,
            fill=0.0,
        ).astype(bool)
        fixed_mask = tissue_mask(fixed_rgb)
        # Restrict evaluation/optimization to mutually supported tissue with a
        # small tolerance band.  This removes BF-only clamps, shadows, and
        # slide borders without assuming the serial stained section is exact.
        support_radius = max(3, int(round(max(fixed_shape) / 80)))
        fixed_native_mask = fixed_mask
        baseline_native_mask = baseline_mask
        fixed_support = morphology.binary_dilation(
            baseline_native_mask, morphology.disk(support_radius)
        )
        moving_support = morphology.binary_dilation(
            fixed_native_mask, morphology.disk(support_radius)
        )
        fixed_mask = fixed_native_mask & fixed_support
        baseline_mask = baseline_native_mask & moving_support
        fixed_gray = _grayscale(fixed_rgb)
        baseline_gray = _grayscale(baseline_rgb)
        before = registration_metrics(fixed_gray, baseline_gray, fixed_mask, baseline_mask)
        if before["overlap_fraction"] < 0.15:
            raise ValueError(
                "The coarse BF–microscopy tissue overlap is below 15%. Use Manual affine first, "
                "then run automatic registration again."
            )

        progress("affine", 0.20, "Starting multiresolution mutual-information affine refinement")
        affine_transform, residual_moving_to_fixed, affine_gray, affine_mask = _run_affine(
            fixed_gray,
            baseline_gray,
            fixed_mask,
            baseline_mask,
            progress=progress,
            cancelled=cancelled,
        )
        affine_metrics = registration_metrics(
            fixed_gray, affine_gray, fixed_mask, affine_mask & moving_support
        )
        affine_safe, affine_warnings = _metric_improvement(before, affine_metrics)
        constraints_safe, constraint_warnings = _affine_constraints(
            residual_moving_to_fixed, fixed_overview.pixel_to_world, fixed_shape
        )
        affine_warnings.extend(constraint_warnings)
        already_close = (
            float(before.get("tissue_dice", 0.0)) >= 0.90
            and float(before.get("overlap_fraction", 0.0)) >= 0.90
        )

        # A close coarse transform sometimes makes the unrestricted affine
        # optimizer chase sampling noise.  Retry once with a similarity model,
        # denser deterministic sampling, and a smaller step before deciding
        # that the current transform is already optimal at this resolution.
        if (not affine_safe or not constraints_safe) and already_close:
            progress("affine", 0.54, "Retrying a stability-constrained fine alignment")
            (
                fine_transform,
                fine_residual,
                fine_gray,
                fine_mask,
            ) = _run_affine(
                fixed_gray,
                baseline_gray,
                fixed_mask,
                baseline_mask,
                progress=progress,
                cancelled=cancelled,
                fine_mode=True,
            )
            fine_metrics = registration_metrics(
                fixed_gray, fine_gray, fixed_mask, fine_mask & moving_support
            )
            fine_safe, fine_warnings = _metric_improvement(before, fine_metrics)
            fine_constraints_safe, fine_constraint_warnings = _affine_constraints(
                fine_residual, fixed_overview.pixel_to_world, fixed_shape
            )
            fine_warnings.extend(fine_constraint_warnings)
            if fine_safe and fine_constraints_safe:
                affine_transform = fine_transform
                residual_moving_to_fixed = fine_residual
                affine_gray = fine_gray
                affine_mask = fine_mask
                affine_metrics = fine_metrics
                affine_safe = True
                constraints_safe = True
                affine_warnings = [
                    "Used stability-constrained fine refinement because the unrestricted "
                    "affine was not measurably safe."
                ]
            else:
                affine_warnings = list(
                    dict.fromkeys([*affine_warnings, *fine_warnings])
                )
        if not affine_safe or not constraints_safe:
            # A coarse transform can already be at (or below) the resolution
            # at which this multimodal optimizer can measure improvement.  In
            # that case an unchanged result is a valid outcome, not a failed
            # background job.  Keep truly invalid inputs (low overlap, offline
            # source, malformed transform) as errors, but surface a safe
            # no-op candidate for an optimizer result that simply is not
            # better than the current registration.
            if already_close:
                summary = (
                    "The current alignment is already close at the automatic registration "
                    "resolution; no measurable safe improvement was found, so it was retained."
                )
            else:
                summary = (
                    "Automatic refinement did not find a measurably safer transform; the current "
                    "alignment was retained. Use Manual affine if a local mismatch is still visible."
                )
            # A rejected optimizer proposal is expected when the current
            # transform is already converged.  Do not expose internal metric
            # rejection text as if the background job had failed.
            warnings = [summary] if already_close else [summary, *affine_warnings]
            warnings = list(dict.fromkeys(item for item in warnings if item))
            progress("qc", 0.95, "Keeping the current alignment after quality checks")
            _check_cancelled(cancelled)
            candidate = {
                "candidate_id": uuid.uuid4().hex,
                "provider_id": self.provider_id,
                "algorithm_version": ALGORITHM_VERSION,
                "created_at": time.time(),
                "source_signature": layer.get("source_signature", {}),
                "initial_registration_revision": int(layer.get("registration_revision", 0)),
                "target_revision": target_revision(store),
                "target_kind": "tissue",
                "outcome": "no_change",
                "baseline_metrics": before,
                "rejected_metrics": {"affine": affine_metrics},
                "variants": {},
                "recommended_variant": "current",
                "warnings": warnings,
            }
            progress("done", 1.0, "Current alignment retained; no safe change is needed")
            return candidate

        baseline_pixel_to_source = np.linalg.inv(
            np.linalg.inv(fixed_overview.pixel_to_world) @ current_affine
        )
        candidate_affine = (
            fixed_overview.pixel_to_world
            @ residual_moving_to_fixed
            @ np.linalg.inv(fixed_overview.pixel_to_world)
            @ moving_pixel_to_world
            @ np.linalg.inv(overview_to_full)
        )
        affine_variant = {
            "affine": candidate_affine.tolist(),
            "thin_plate_spline": None,
            "metrics": affine_metrics,
        }

        warnings = list(affine_warnings)
        deformable_variant: dict[str, Any] | None = None
        progress("deformable", 0.66, "Starting guarded local deformation")
        try:
            bspline, deformable_gray, deformable_mask = _run_bspline(
                fixed_gray,
                affine_gray,
                fixed_mask,
                affine_mask,
                progress=progress,
                cancelled=cancelled,
            )
            deformable_metrics = registration_metrics(
                fixed_gray, deformable_gray, fixed_mask, deformable_mask & moving_support
            )
            deformation_improved, deformation_warnings = _metric_improvement(
                affine_metrics, deformable_metrics
            )
            source, target, _ = _control_points(
                fixed_mask & deformable_mask,
                bspline,
                np.linalg.inv(residual_moving_to_fixed),
                baseline_pixel_to_source,
                fixed_overview.pixel_to_world,
            )
            fixed_corners = _homogeneous(
                np.array(
                    [[0, 0], [fixed_shape[1], 0], [fixed_shape[1], fixed_shape[0]], [0, fixed_shape[0]]],
                    dtype=float,
                ),
                fixed_overview.pixel_to_world,
            )
            tissue_diagonal = float(
                np.linalg.norm(fixed_corners.max(axis=0) - fixed_corners.min(axis=0))
            )
            tps, tps_stats, tps_warnings = _validate_tps(
                source, target, candidate_affine, tissue_diagonal
            )
            deformation_warnings.extend(tps_warnings)
            deformable_metrics.update(tps_stats)
            if deformation_improved and not tps_warnings:
                deformable_variant = {
                    "affine": np.asarray(tps.affine_part, dtype=float).tolist(),
                    "thin_plate_spline": tps.to_dict(),
                    "metrics": deformable_metrics,
                }
            else:
                warnings.append(
                    "Local deformation did not pass quality checks; the affine result remains available."
                )
                warnings.extend(deformation_warnings)
        except RegistrationCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - guarded fallback is intentional
            warnings.append(
                f"Local deformation was unavailable ({type(exc).__name__}: {exc}); using affine refinement."
            )

        progress("qc", 0.95, "Validating candidate and preparing preview")
        _check_cancelled(cancelled)
        variants: dict[str, Any] = {"affine": affine_variant}
        if deformable_variant is not None:
            variants["deformable"] = deformable_variant
        candidate = {
            "candidate_id": uuid.uuid4().hex,
            "provider_id": self.provider_id,
            "algorithm_version": ALGORITHM_VERSION,
            "created_at": time.time(),
            "source_signature": layer.get("source_signature", {}),
            "initial_registration_revision": int(layer.get("registration_revision", 0)),
            "target_revision": target_revision(store),
            "target_kind": "tissue",
            "outcome": "candidate",
            "baseline_metrics": before,
            "variants": variants,
            "recommended_variant": "deformable" if deformable_variant is not None else "affine",
            "warnings": warnings,
        }
        progress("done", 1.0, "Automatic registration candidate is ready to preview")
        return candidate


register_provider(TransmodalityMIProvider())
