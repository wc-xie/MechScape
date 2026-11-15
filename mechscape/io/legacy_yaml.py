"""
Reader for the legacy ``{project}_OmicsLayer.yaml`` (v0.1) produced by
``tools/Mechanomics_layer_generator.py`` + ``Mechanomics_coordinate_registration.py``.

Used only by :mod:`mechscape.migrate` to lift existing samples into the
``SpatialData`` store.  Not a supported input format going forward.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
import yaml


@dataclass
class LegacyNiche:
    id: str
    label: str
    file_type: str
    timestamp: str
    path: str
    x_um: Optional[float]
    y_um: Optional[float]
    area_w_um: Optional[float]
    area_h_um: Optional[float]
    px_w: Optional[int]
    px_h: Optional[int]


@dataclass
class LegacyLayer:
    yaml_path: Path
    base_dir: Path
    version: str
    description: str
    channels: list[dict[str, Any]]
    reference_image: dict[str, Any]
    niches_properties: dict[str, Any]
    niches: list[LegacyNiche]

    # --- reference image geometry -------------------------------------- #
    @property
    def pixel_to_um(self) -> Optional[float]:
        cal = self.reference_image.get("calibration", {})
        val = cal.get("pixel_to_um_ratio")
        return float(val) if isinstance(val, (int, float)) else None

    @property
    def merge_origin_um(self) -> Optional[tuple[float, float]]:
        """Origin from the *merge* (``bounds_um.min_x/min_y``)."""
        b = self.reference_image.get("bounds_um")
        if b and isinstance(b.get("min_x"), (int, float)):
            return float(b["min_x"]), float(b["min_y"])
        return None

    @property
    def registered_origin_um(self) -> Optional[tuple[float, float]]:
        """Origin after interactive registration (``coordinate_origin_um``)."""
        o = self.reference_image.get("coordinate_origin_um")
        if o and isinstance(o.get("x"), (int, float)):
            return float(o["x"]), float(o["y"])
        return None

    @property
    def image_file(self) -> Optional[Path]:
        rel = self.reference_image.get("relative_image_path")
        if not rel:
            return None
        p = self.base_dir / rel
        return p if p.exists() else None

    @property
    def was_registered(self) -> bool:
        m, r = self.merge_origin_um, self.registered_origin_um
        return bool(m and r and not np.allclose(m, r, atol=1e-3))

    def positions_um(self) -> np.ndarray:
        """``(n, 2)`` array of ``[x_um, y_um]`` for niches that have a position."""
        rows = [(n.x_um, n.y_um) for n in self.niches if n.x_um is not None and n.y_um is not None]
        return np.asarray(rows, dtype=float) if rows else np.empty((0, 2))


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) else None


def read_legacy_layer(yaml_path: str | Path) -> LegacyLayer:
    yaml_path = Path(yaml_path)
    config = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    mech = config.get("Mechanomics")
    if mech is None:
        raise ValueError(f"{yaml_path} has no top-level 'Mechanomics' key")

    niches: list[LegacyNiche] = []
    for n in mech.get("niches", []):
        pos = n.get("position", {}) or {}
        area = n.get("area", {}) or {}
        px = n.get("pixel", {}) or {}
        niches.append(
            LegacyNiche(
                id=str(n.get("id", "")),
                label=str(n.get("label", "unknown")),
                file_type=str(n.get("file_type", "unknown")),
                timestamp=str(n.get("timestamp", "unknown")),
                path=str(n.get("path", "")),
                x_um=_num(pos.get("x")),
                y_um=_num(pos.get("y")),
                area_w_um=_num(area.get("width")),
                area_h_um=_num(area.get("height")),
                px_w=int(px["width"]) if isinstance(px.get("width"), (int, float)) else None,
                px_h=int(px["height"]) if isinstance(px.get("height"), (int, float)) else None,
            )
        )

    return LegacyLayer(
        yaml_path=yaml_path,
        base_dir=yaml_path.parent,
        version=str(mech.get("version", "0.1")),
        description=str(mech.get("description", "")),
        channels=list(mech.get("channels", [])),
        reference_image=dict(mech.get("reference_image", {})),
        niches_properties=dict(mech.get("niches_properties", {})),
        niches=niches,
    )
