"""
Reader / engine adapter for BioAFM optical calibration tiles.

Wraps ``tools/bioafm_image_merger`` (``TissueImageMerger`` + ``ImageDownsampler``)
so the raw ``optical-calibration-*.jpk-opt-cal`` + ``snapshot-*.jpg`` format
never leaks past stage 1.  The merge maths itself is not reimplemented.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

import numpy as np
from PIL import Image

from mechscape._paths import ensure_tools_on_path

Image.MAX_IMAGE_PIXELS = None  # merged tissue images are legitimately huge

OverlapHandling = Literal["last", "first", "average"]


@dataclass
class MergeParams:
    overlap_handling: OverlapHandling = "last"
    use_gpu: bool = True
    apply_rotation: bool = True
    tile_rotation_deg: Optional[float] = 270.0  # None -> keep each tile's parsed rotation
    output_resolution: float | Literal["auto", "half", "quarter"] = "auto"
    downsample_factors: tuple[int, ...] = (10,)


@dataclass
class MergeResult:
    image: np.ndarray                       # (H, W, 3) uint8, full resolution
    downscales: dict[int, np.ndarray] = field(default_factory=dict)
    coord_info: dict[str, Any] = field(default_factory=dict)   # get_coordinate_info() output
    downscale_metadata: dict[int, dict] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    n_tiles: int = 0


def _resolve_resolution(setting, base_resolution: float) -> Optional[float]:
    if setting == "auto":
        return None
    if setting == "half":
        return base_resolution / 2
    if setting == "quarter":
        return base_resolution / 4
    return float(setting)


def merge_optical_tiles(tiling_folder: str | Path, params: MergeParams) -> MergeResult:
    """Merge a BioAFM tiling folder into one tissue image + downscales + coord info."""
    ensure_tools_on_path()
    from bioafm_image_merger import ImageDownsampler, TissueImageMerger

    folder = Path(tiling_folder)
    if not folder.is_dir():
        raise NotADirectoryError(folder)

    merger = TissueImageMerger(str(folder), use_gpu=params.use_gpu)
    merger.load_all_calibrations()
    if not merger.calibrations:
        raise ValueError(f"no usable optical-calibration files in {folder}")

    if params.tile_rotation_deg is not None:
        for cal in merger.calibrations:
            cal.rotation_deg = float(params.tile_rotation_deg)

    first = merger.calibrations[0]
    base_resolution = first.image_width / first.region_width
    out_res = _resolve_resolution(params.output_resolution, base_resolution)

    merger.merge_images(
        output_resolution=out_res,
        overlap_handling=params.overlap_handling,
        apply_rotation=params.apply_rotation,
    )

    result = MergeResult(
        image=np.asarray(merger.merged_image),
        coord_info=merger.get_coordinate_info(),
        summary=merger.get_summary(),
        n_tiles=len(merger.calibrations),
    )

    if params.downsample_factors:
        ds = ImageDownsampler(merger.merged_image, result.coord_info)
        for factor in params.downsample_factors:
            result.downscales[factor] = np.asarray(ds.downsample(factor))
            result.downscale_metadata[factor] = ds.get_metadata(factor)
    return result


def estimate_merge_memory_gb(tiling_folder: str | Path, params: MergeParams) -> dict[str, Any]:
    """Pre-flight canvas-size / memory estimate (ported from the legacy GUI)."""
    ensure_tools_on_path()
    from bioafm_image_merger import TissueImageMerger

    merger = TissueImageMerger(str(tiling_folder), use_gpu=False)
    merger.load_all_calibrations()
    min_x, max_x, min_y, max_y = merger.calculate_canvas_size()
    first = merger.calibrations[0]
    base_resolution = first.image_width / first.region_width
    resolution = _resolve_resolution(params.output_resolution, base_resolution) or base_resolution
    w = int((max_x - min_x) * resolution)
    h = int((max_y - min_y) * resolution)
    if params.overlap_handling == "average":
        gb = (h * w * 3 * 8 + h * w * 8) / 1024**3
    else:
        gb = (h * w * 3) / 1024**3
    return {"canvas_px": (w, h), "estimated_gb": round(gb, 2), "n_tiles": len(merger.calibrations)}


def load_merged_image(
    image_path: str | Path, coord_json_path: str | Path | None = None
) -> tuple[np.ndarray, dict[str, Any]]:
    """
    Load an already-merged tissue image + its coordinate metadata (for migration
    of legacy ``*_merged*.jpg`` + ``*.json`` outputs).
    """
    image_path = Path(image_path)
    img = np.asarray(Image.open(image_path).convert("RGB"))

    if coord_json_path is None:
        candidate = image_path.with_suffix(".json")
        coord_json_path = candidate if candidate.exists() else None
    coord_info: dict[str, Any] = {}
    if coord_json_path and Path(coord_json_path).exists():
        coord_info = json.loads(Path(coord_json_path).read_text())
        coord_info.setdefault("coordinate_frame", "legacy-unspecified")
    return img, coord_info
