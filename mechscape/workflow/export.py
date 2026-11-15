"""
Backwards-compatibility writer: emit a legacy ``{project}_OmicsLayer.yaml`` view
from the store so the existing napari viewer (``omics_io``) keeps loading a
sample during the transition.  This is a lossy export, not a supported format.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from mechscape import COORD_REGISTERED
from mechscape.io.store import IMAGE_KEY, TABLE_KEY, MechStore


def export_legacy_yaml(store: MechStore, out_path: str | Path | None = None) -> Path:
    import yaml
    from spatialdata.transformations import get_transformation

    ad = store.sdata.tables[TABLE_KEY]
    su = store.manifest.get("stage_um", {})
    reg = store.manifest.get("registration")

    # channel list
    channels = [
        {
            "name": name,
            "type": name,
            "unit": ad.var.loc[name, "unit"] or "unitless",
            "source": str(ad.var.loc[name, "source"]) if "source" in ad.var else "fitted",
        }
        for name in ad.var_names
    ]

    # reference image block
    upp = su.get("um_per_pixel")
    ref: dict[str, Any] = {
        "relative_image_path": f"{store.sample_id}_tissue.png",  # not written here
        "calibration": {"pixel_to_um_ratio": upp},
        "physical_scale": {"unit": "um", "pixel_size": {"x": upp, "y": upp}},
        "coordinate_origin_um": {
            "x": su.get("origin_x_um"),
            "y": su.get("origin_y_um"),
        },
    }
    if reg and IMAGE_KEY in store.sdata.images and COORD_REGISTERED in get_transformation(
        store.sdata.images[IMAGE_KEY], get_all=True
    ):
        aff = get_transformation(
            store.sdata.images[IMAGE_KEY], to_coordinate_system=COORD_REGISTERED
        ).to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
        ref["coordinate_origin_um"] = {"x": float(aff[0, 2]), "y": float(aff[1, 2])}
        ref["registration"] = {"method": reg["method"], "affine": np.asarray(aff).tolist()}

    # niches
    sp = ad.obsm["spatial"]
    X = np.asarray(ad.X)
    niches = []
    for i in range(ad.n_obs):
        row = ad.obs.iloc[i]
        niche = {
            "id": str(row.get("niche_id", f"{i + 1:03d}")),
            "label": str(row.get("label", "unknown")),
            "file_type": str(row.get("file_type", "unknown")),
            "timestamp": str(row.get("timestamp", "unknown")),
            "position": {"x": float(sp[i, 0]), "y": float(sp[i, 1])},
            "area": {
                "width": _f(row.get("area_width_um")),
                "height": _f(row.get("area_height_um")),
            },
            "channels": {
                ch: (float(X[i, j]) if np.isfinite(X[i, j]) else None)
                for j, ch in enumerate(ad.var_names)
            },
        }
        niches.append(niche)

    doc = {
        "Mechanomics": {
            "version": 0.2,
            "description": "exported from a mechscape SpatialData store (legacy-compat view)",
            "channels": channels,
            "reference_image": ref,
            "niches_properties": {"physical_scale": "um", "origin": "top-left"},
            "niches": niches,
        }
    }

    out_path = Path(out_path) if out_path else store.path.with_name(
        f"{store.sample_id}_OmicsLayer.yaml"
    )
    out_path.write_text(yaml.safe_dump(doc, sort_keys=False, default_flow_style=False), encoding="utf-8")
    return out_path


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
