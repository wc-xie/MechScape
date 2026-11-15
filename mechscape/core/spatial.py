"""
Coordinate-system helpers.

The merged optical image and the mechanomics table are placed in one shared
``stage_um`` coordinate system (sample-surface frame, micrometres) at merge /
layer time.  The historical name is retained for compatibility.  Stage 3
(``mechscape.align``) later adds a ``registered`` system as a
transformation between them.  A custom thin-plate-spline transformation type is
added in :mod:`mechscape.align` (Phase 4); this module only covers the linear
setup shared by every stage.
"""

from __future__ import annotations

from typing import Any

from spatialdata.transformations import (
    Affine,
    Identity,
    Scale,
    Sequence,
    Translation,
)

from mechscape import COORD_STAGE_UM

# axis order used everywhere for 2-D transforms
AXES: tuple[str, str] = ("x", "y")


def pixel_to_stage_um(um_per_pixel: float, origin_x_um: float, origin_y_um: float) -> Sequence:
    """
    Build the image-pixel -> ``stage_um`` transformation.

    The merged image's pixel ``(0, 0)`` sits at physical ``(origin_x_um,
    origin_y_um)`` and one pixel spans ``um_per_pixel`` micrometres on both
    axes (BioAFM optical merge is isotropic).
    """
    return Sequence(
        [
            Scale([um_per_pixel, um_per_pixel], axes=AXES),
            Translation([origin_x_um, origin_y_um], axes=AXES),
        ]
    )


def stage_um_from_merge_coord_info(coord_info: dict[str, Any]) -> tuple[float, float, float]:
    """
    Derive ``(um_per_pixel, origin_x_um, origin_y_um)`` from
    ``TissueImageMerger.get_coordinate_info()`` (or the downsampler JSON, which
    carries the same keys with the factor already applied).
    """
    if "meter_per_pixel" in coord_info:
        um_per_pixel = float(coord_info["meter_per_pixel"]) * 1e6
    elif "mm_per_pixel" in coord_info:
        um_per_pixel = float(coord_info["mm_per_pixel"]) * 1e3
    else:
        um_per_pixel = 1e6 / float(coord_info["pixel_to_meter_ratio"])

    bounds = coord_info.get("canvas_bounds_meters") or {}
    if bounds:
        origin_x_um = float(bounds["min_x"]) * 1e6
        origin_y_um = float(bounds["min_y"]) * 1e6
    else:
        bounds_mm = coord_info["canvas_bounds_mm"]
        origin_x_um = float(bounds_mm["min_x"]) * 1e3
        origin_y_um = float(bounds_mm["min_y"]) * 1e3
    return um_per_pixel, origin_x_um, origin_y_um


def identity_to_stage_um() -> dict[str, Identity]:
    """Transformation dict for elements in sample-surface micrometres."""
    return {COORD_STAGE_UM: Identity()}


def affine_2d(matrix) -> Affine:
    """Wrap a 3x3 (or 2x3) homogeneous matrix as an xy->xy :class:`Affine`."""
    import numpy as np

    m = np.asarray(matrix, dtype=float)
    if m.shape == (2, 3):
        m = np.vstack([m, [0.0, 0.0, 1.0]])
    if m.shape != (3, 3):
        raise ValueError(f"expected 3x3 or 2x3 matrix, got {m.shape}")
    return Affine(m, input_axes=AXES, output_axes=AXES)
