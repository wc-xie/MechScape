"""
Stage 1 — optical tilt merge (Mechanomics only).

Pure op over the store: merge the BioAFM ``optical-calibration-*.jpk-opt-cal`` +
``snapshot-*.jpg`` tiles into one multiscale tissue image in the sample-surface
coordinate system (stored under the compatibility name ``stage_um``), with
provenance and a QC report.  The merge maths is
``tools/mechscape._backends.bioafm_image_merger`` (called, not reimplemented).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from mechscape.io.hashing import combined_hash, hash_config, hash_path
from mechscape.models.provenance import OpRecord
from mechscape.science.spatial import stage_um_from_merge_coord_info
from mechscape.io.optical_cal import MergeParams, estimate_merge_memory_gb, merge_optical_tiles
from mechscape.io.store import IMAGE_KEY, MechStore
from mechscape.models.config import TiltMergeConfig
from mechscape.application.processing.qc import tilt_merge_report

OP_VERSION = "0.2.0"
OP_NAME = "tilt_merge"


def _content_hash(cfg: TiltMergeConfig) -> str:
    return combined_hash(OP_VERSION, hash_config(cfg), hash_path(cfg.tiling_folder))


def tilt_merge(
    store: MechStore,
    cfg: TiltMergeConfig,
    *,
    force: bool = False,
    qc: bool = True,
) -> dict:
    """
    Run stage 1 against ``store``.

    Returns a dict of metrics.  Skips work (returns the cached metrics) when the
    tiling folder + config hash matches the last recorded run and ``force`` is
    False.
    """
    chash = _content_hash(cfg)
    prior = _last_run(store)
    if prior and prior.get("content_hash") == chash and IMAGE_KEY in store.sdata.images and not force:
        return {**prior.get("metrics", {}), "skipped": True}

    params = MergeParams(
        overlap_handling=cfg.overlap_handling,
        use_gpu=cfg.use_gpu,
        apply_rotation=cfg.apply_rotation,
        tile_rotation_deg=cfg.tile_rotation_deg,
        output_resolution=cfg.output_resolution,
        downsample_factors=tuple(cfg.downsample_factors),
    )

    estimate = estimate_merge_memory_gb(cfg.tiling_folder, params)
    if estimate["estimated_gb"] > cfg.memory_warn_gb:
        import warnings

        warnings.warn(
            f"tilt_merge: estimated {estimate['estimated_gb']} GB for a "
            f"{estimate['canvas_px'][0]}x{estimate['canvas_px'][1]} canvas; "
            f"consider output_resolution='half' or overlap_handling='last'"
        )

    result = merge_optical_tiles(cfg.tiling_folder, params)
    um_per_pixel, origin_x, origin_y = stage_um_from_merge_coord_info(result.coord_info)

    store.put_image(
        result.image,
        um_per_pixel=um_per_pixel,
        origin_x_um=origin_x,
        origin_y_um=origin_y,
        scale_factors=[2, 2, 2, 2],
    )
    store.manifest.setdefault("stage_um", {})
    store.manifest["stage_um"] = {
        "coordinate_frame": result.coord_info.get("coordinate_frame", "sample-surface"),
        "um_per_pixel": um_per_pixel,
        "origin_x_um": origin_x,
        "origin_y_um": origin_y,
        "canvas_bounds_um": {
            k: v * 1e6 for k, v in result.coord_info["canvas_bounds_meters"].items()
        },
    }

    metrics = {
        "n_tiles": result.n_tiles,
        "merged_px": list(result.coord_info["image_size_pixels"].values()),
        "um_per_pixel": um_per_pixel,
        "estimated_gb": estimate["estimated_gb"],
        "downscales": list(result.downscales),
    }

    qc_path: Optional[Path] = None
    if qc:
        qc_path = tilt_merge_report(store.sample_id, result, store.qc_dir)
        metrics["qc_report"] = str(qc_path)

    store.add_provenance(
        OpRecord(
            op=OP_NAME,
            op_version=OP_VERSION,
            params=cfg.model_dump(mode="json"),
            inputs={"tiling_folder": str(cfg.tiling_folder), "n_tiles": result.n_tiles},
            outputs={"image": IMAGE_KEY, "downscales": list(result.downscales)},
            metrics=metrics,
            content_hash=chash,
        )
    )
    return metrics


def _last_run(store: MechStore) -> Optional[dict]:
    runs = store.provenance().get(OP_NAME, [])
    return runs[-1] if runs else None
