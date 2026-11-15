"""
One-time converter: legacy ``{project}_OmicsLayer.yaml`` -> ``<sample>.mscape.zarr``.

Lifts existing Mechanomics samples (niche layout, declared channels, merged
reference image, and any interactive registration) into the SpatialData store so
nothing under ``omics_data/`` is stranded.  The legacy YAML is not a supported
input going forward — new samples run the pipeline (``mechscape run``).
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from anndata import AnnData

from mechscape import __version__
from mechscape.models.channels import normalize_channel
from mechscape.models.provenance import OpRecord
from mechscape.science.spatial import pixel_to_stage_um, stage_um_from_merge_coord_info
from mechscape.io.legacy_yaml import LegacyLayer, read_legacy_layer
from mechscape.io.optical_cal import load_merged_image
from mechscape.io.store import MechStore

OP_VERSION = "0.1.0"


def _channels_dataframe(layer: LegacyLayer) -> pd.DataFrame:
    """Normalise the declared channel list; keep raw entries in a fallback."""
    rows: list[dict] = []
    seen: set[str] = set()
    for ch in layer.channels:
        raw_name = str(ch.get("name", "")).strip()
        unit = ch.get("unit")
        try:
            mc = normalize_channel(
                raw_name, unit, source=ch.get("source") if ch.get("source") in
                ("raw", "fitted", "derived", "integrated", "calculated") else None,
                description=ch.get("description"),
            )
        except Exception as exc:  # unknown quantity / unit — keep going
            warnings.warn(f"channel {raw_name!r}: {exc}; kept as legacy-only")
            continue
        if mc.name in seen:
            continue
        seen.add(mc.name)
        rows.append(
            {
                "channel": mc.name,
                "raw_name": mc.raw_name,
                "quantity": mc.quantity,
                "unit": mc.unit,
                "source": mc.source,
                "model": mc.model or "",
                "unit_factor": mc.unit_factor,
            }
        )
    if not rows:  # nothing normalised — at least record placeholders
        rows = [{"channel": "young_modulus", "raw_name": "young_modulus",
                 "quantity": "Young's modulus", "unit": "Pa", "source": "fitted",
                 "model": "hertz", "unit_factor": 1.0}]
    df = pd.DataFrame(rows).set_index("channel")
    return df


def _build_anndata(layer: LegacyLayer, var: pd.DataFrame) -> AnnData:
    placed = [n for n in layer.niches if n.x_um is not None and n.y_um is not None]
    n_obs, n_var = len(placed), len(var)
    obs = pd.DataFrame(
        {
            "niche_id": [n.id for n in placed],
            "label": [n.label for n in placed],
            "file_type": [n.file_type for n in placed],
            "timestamp": [n.timestamp for n in placed],
            "source_tsv": [n.path for n in placed],
            "area_width_um": [n.area_w_um for n in placed],
            "area_height_um": [n.area_h_um for n in placed],
            "grid_px_x": [n.px_w for n in placed],
            "grid_px_y": [n.px_h for n in placed],
        }
    )
    obs.index = obs["niche_id"].astype(str)
    adata = AnnData(
        X=np.full((n_obs, n_var), np.nan, dtype="float32"),
        obs=obs,
        var=var,
    )
    adata.obsm["spatial"] = np.array([[n.x_um, n.y_um] for n in placed], dtype=float)
    # anndata's zarr writer rejects nested dicts/lists in uns -> store as a JSON string
    adata.uns["legacy"] = json.dumps(
        {
            "yaml": str(layer.yaml_path),
            "version": layer.version,
            "description": layer.description,
            "channels": layer.channels,
            "reference_image": layer.reference_image,
            "niches_properties": layer.niches_properties,
            "n_niches_total": len(layer.niches),
            "n_niches_unplaced": len(layer.niches) - n_obs,
        }
    )
    return adata


def _site_shapes(adata: AnnData):
    import geopandas as gpd
    from shapely.geometry import Point, box

    geoms = []
    for (x, y), w, h in zip(
        adata.obsm["spatial"],
        adata.obs["area_width_um"].fillna(0).to_numpy(),
        adata.obs["area_height_um"].fillna(0).to_numpy(),
    ):
        if w and h:
            geoms.append(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        else:
            geoms.append(Point(x, y).buffer(25.0))
    return gpd.GeoDataFrame({"geometry": geoms, "niche_id": adata.obs["niche_id"].values})


def migrate_layer(
    yaml_path: str | Path,
    out_path: Optional[str | Path] = None,
    *,
    overwrite: bool = False,
) -> MechStore:
    """Convert one legacy OmicsLayer YAML to a ``.mscape.zarr`` store."""
    layer = read_legacy_layer(yaml_path)
    sample_id = Path(yaml_path).stem.replace("_OmicsLayer", "")
    out_path = Path(out_path) if out_path else layer.base_dir / f"{sample_id}.mscape.zarr"

    # ---- reference image + geometry ---------------------------------- #
    if layer.image_file is None:
        raise FileNotFoundError(
            f"reference image not found: {layer.reference_image.get('relative_image_path')!r}"
        )
    image, coord_info = load_merged_image(layer.image_file)

    if coord_info:
        um_per_pixel, origin_x, origin_y = stage_um_from_merge_coord_info(coord_info)
    elif layer.pixel_to_um and layer.merge_origin_um:
        um_per_pixel = layer.pixel_to_um
        origin_x, origin_y = layer.merge_origin_um
    elif layer.pixel_to_um and layer.registered_origin_um:
        um_per_pixel = layer.pixel_to_um
        origin_x, origin_y = layer.registered_origin_um
    else:
        raise ValueError("cannot determine image scale/origin from YAML or sibling JSON")

    # ---- store ------------------------------------------------------- #
    store = MechStore.create(out_path, sample_id, overwrite=overwrite)
    store.put_image(
        image,
        um_per_pixel=um_per_pixel,
        origin_x_um=origin_x,
        origin_y_um=origin_y,
        scale_factors=[2, 2, 2],
    )
    store.manifest["stage_um"] = {
        "coordinate_frame": coord_info.get("coordinate_frame", "legacy-unspecified"),
        "um_per_pixel": float(um_per_pixel),
        "origin_x_um": float(origin_x),
        "origin_y_um": float(origin_y),
    }

    var = _channels_dataframe(layer)
    adata = _build_anndata(layer, var)
    store.put_table(adata)
    store.put_site_shapes(_site_shapes(adata))

    # ---- carry over interactive registration ----------------------- #
    if layer.was_registered:
        rx, ry = layer.registered_origin_um  # type: ignore[misc]
        store.set_registered_transform(pixel_to_stage_um(um_per_pixel, rx, ry))

    store.add_provenance(
        OpRecord(
            op="migrate",
            op_version=OP_VERSION,
            params={"source": "legacy_omicslayer_yaml"},
            inputs={"yaml": str(layer.yaml_path), "image": str(layer.image_file)},
            outputs={
                "store": str(out_path),
                "n_sites": int(adata.n_obs),
                "n_channels": int(adata.n_vars),
            },
            metrics={
                "n_niches_total": len(layer.niches),
                "n_niches_placed": int(adata.n_obs),
                "was_registered": layer.was_registered,
                "um_per_pixel": um_per_pixel,
            },
        )
    )
    return store
