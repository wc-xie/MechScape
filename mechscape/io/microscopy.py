"""Linked SVS/OME-TIFF catalog and viewport tile helpers.

The microscopy catalog lives in the root MechScape manifest.  Linked pixels
remain in their source file; only small viewport tiles are decoded on demand.
This module deliberately has no import-time dependency on tifffile so ordinary
projects remain lightweight.
"""

from __future__ import annotations

import hashlib
import io
import math
import time
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np


CATALOG_VERSION = "1.0"
TILE_SIZE = 256


def _catalog(store) -> dict[str, Any]:
    return store.manifest.setdefault(
        "microscopy_catalog", {"version": CATALOG_VERSION, "layers": []}
    )


def _layer(store, layer_id: str) -> dict[str, Any]:
    layer = next(
        (item for item in _catalog(store).get("layers", []) if item.get("id") == layer_id),
        None,
    )
    if layer is None:
        raise LookupError(f"No microscopy layer named {layer_id!r}")
    return layer


def _source_signature(path: Path) -> dict[str, Any]:
    stat = path.stat()
    digest = hashlib.blake2b(digest_size=16)
    with path.open("rb") as handle:
        digest.update(handle.read(128 * 1024))
        if stat.st_size > 128 * 1024:
            handle.seek(max(0, stat.st_size - 64 * 1024))
            digest.update(handle.read(64 * 1024))
    return {
        "size": int(stat.st_size),
        "mtime_ns": int(stat.st_mtime_ns),
        "header_hash": digest.hexdigest(),
    }


def _resolved_source_path(layer: dict[str, Any], store=None) -> Path:
    """Return a linked source, including after its project folder was moved.

    Linked microscopy paths are retained as provenance, but projects are often
    reorganized as a unit on an external drive.  When the recorded absolute
    path is gone, look only beside the current store and one project directory
    above it.  Matching the recorded size and mtime keeps this bounded fallback
    from silently substituting an unrelated slide with the same filename.
    """
    recorded = Path(str(layer.get("source_path", ""))).expanduser()
    if recorded.is_file() or store is None or not getattr(store, "path", None):
        return recorded

    store_parent = Path(store.path).resolve().parent
    project_root = store_parent.parent
    candidates = [
        store_parent / recorded.name,
        project_root / recorded.name,
    ]
    try:
        candidates.extend(
            child / recorded.name
            for child in project_root.iterdir()
            if child.is_dir() and not child.name.startswith(".")
        )
    except OSError:
        pass

    expected = layer.get("source_signature", {})
    expected_size = expected.get("size")
    expected_mtime = expected.get("mtime_ns")
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            stat = candidate.stat()
        except OSError:
            continue
        if not candidate.is_file():
            continue
        if expected_size is not None and int(expected_size) != stat.st_size:
            continue
        if expected_mtime is not None and int(expected_mtime) != stat.st_mtime_ns:
            continue
        return candidate
    return recorded


def _source_state(layer: dict[str, Any], store=None) -> tuple[bool, bool, Path]:
    path = _resolved_source_path(layer, store)
    if not path.is_file():
        return True, False, path
    expected = layer.get("source_signature", {})
    try:
        stat = path.stat()
    except OSError:
        return True, False, path
    changed = bool(
        expected
        and (
            int(expected.get("size", stat.st_size)) != stat.st_size
            or int(expected.get("mtime_ns", stat.st_mtime_ns)) != stat.st_mtime_ns
        )
    )
    return False, changed, path


def _display_layer(layer: dict[str, Any], store=None) -> dict[str, Any]:
    result = dict(layer)
    offline, changed, resolved_path = _source_state(layer, store)
    registration = layer.get("registration")
    affine = (
        registration.get("affine")
        if isinstance(registration, dict) and registration.get("affine")
        else [
            [float(layer.get("pixel_size_x_um") or 1.0), 0.0, 0.0],
            [0.0, float(layer.get("pixel_size_y_um") or 1.0), 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    result.update(
        offline=offline,
        source_changed=changed,
        resolved_source_path=str(resolved_path),
        source_relocated=str(resolved_path) != str(Path(str(layer.get("source_path", ""))).expanduser()),
        tile_size=TILE_SIZE,
        max_zoom=max(
            0,
            int(math.ceil(math.log2(max(int(layer.get("width", 1)), int(layer.get("height", 1))) / TILE_SIZE))),
        ),
        display_transform={
            "affine": affine,
            "thin_plate_spline": registration.get("thin_plate_spline")
            if isinstance(registration, dict)
            else None,
            "coordinate_system": "stage_um",
        },
    )
    result.setdefault("features_stale", False)
    result.setdefault("feature_channels", [])
    result.setdefault("warnings", [])
    result.setdefault("registered", bool(registration))
    result.setdefault("registration_revision", 0)
    return result


def catalog_json(store) -> dict[str, Any]:
    catalog = _catalog(store)
    return {
        "version": str(catalog.get("version", CATALOG_VERSION)),
        "layers": [_display_layer(layer, store) for layer in catalog.get("layers", [])],
    }


def inspect_source(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve()
    if source.name.startswith("._"):
        raise ValueError("AppleDouble metadata files are not microscopy images")
    suffix = source.name.lower()
    if not (suffix.endswith(".svs") or suffix.endswith(".ome.tif") or suffix.endswith(".ome.tiff")):
        raise ValueError("Microscopy source must be an SVS or OME-TIFF image")
    if not source.is_file():
        raise FileNotFoundError(f"Microscopy source is unavailable: {source}")

    import tifffile

    series_payload: list[dict[str, Any]] = []
    warnings: list[str] = []
    with tifffile.TiffFile(source) as tif:
        for index, series in enumerate(tif.series):
            axes = str(series.axes)
            shape = [int(value) for value in series.shape]
            if "Y" not in axes or "X" not in axes:
                continue
            width = shape[axes.index("X")]
            height = shape[axes.index("Y")]
            levels = []
            for level_index, level in enumerate(series.levels):
                level_shape = [int(value) for value in level.shape]
                level_width = level_shape[level.axes.index("X")]
                level_height = level_shape[level.axes.index("Y")]
                levels.append(
                    {
                        "index": level_index,
                        "width": level_width,
                        "height": level_height,
                        "downsample": float(max(width / level_width, height / level_height)),
                    }
                )
            size_c = shape[axes.index("C")] if "C" in axes else shape[axes.index("S")] if "S" in axes else 1
            is_rgb = "S" in axes and size_c in (3, 4)
            channel_names = ["Red", "Green", "Blue"] if is_rgb else [f"Channel {item + 1}" for item in range(size_c)]
            channels = [
                {
                    "index": item,
                    "name": name,
                    "color": ("#ff0000", "#00ff00", "#0000ff")[item]
                    if is_rgb and item < 3
                    else None,
                }
                for item, name in enumerate(channel_names)
            ]
            series_payload.append(
                {
                    "index": index,
                    "name": str(getattr(series, "name", "") or f"Series {index}"),
                    "axes": axes,
                    "shape": shape,
                    "dtype": str(series.dtype),
                    "width": width,
                    "height": height,
                    "size_t": shape[axes.index("T")] if "T" in axes else 1,
                    "size_z": shape[axes.index("Z")] if "Z" in axes else 1,
                    "size_c": size_c,
                    "levels": levels,
                    "channels": channels,
                    "pixel_size_x_um": None,
                    "pixel_size_y_um": None,
                }
            )
        if not series_payload:
            raise ValueError("No two-dimensional image series was found")
        largest = max(series_payload, key=lambda item: item["width"] * item["height"])
        default_series = int(largest["index"])
        is_rgb = "S" in largest["axes"] and int(largest["size_c"]) in (3, 4)

        pixel_x = pixel_y = None
        try:
            page = tif.series[default_series].pages[0]
            xres = page.tags.get("XResolution")
            yres = page.tags.get("YResolution")
            unit = page.tags.get("ResolutionUnit")
            if xres and yres and unit:
                factor = 25400.0 if int(unit.value) == 2 else 10000.0 if int(unit.value) == 3 else None
                if factor:
                    xv = float(xres.value[0]) / float(xres.value[1])
                    yv = float(yres.value[0]) / float(yres.value[1])
                    pixel_x, pixel_y = factor / xv, factor / yv
        except Exception:
            warnings.append("Physical pixel size could not be read from TIFF metadata.")

    if suffix.endswith((".ome.tif", ".ome.tiff")):
        companion = _matching_multiplex_if_metadata(source)
        if companion:
            if pixel_x is None or pixel_y is None:
                size = companion.get("pixel_size")
                if size is not None:
                    pixel_x = pixel_y = size
                    warnings.append("Pixel size was loaded from the matching MultiplexIF metadata file.")
            names = companion.get("channels", [])
            if len(names) == len(largest["channels"]):
                for item in series_payload:
                    if len(item["channels"]) == len(names):
                        for channel, name in zip(item["channels"], names):
                            channel["name"] = name

    for item in series_payload:
        if item["index"] == default_series:
            item["pixel_size_x_um"] = pixel_x
            item["pixel_size_y_um"] = pixel_y
    display_channels = [channel["name"] for channel in largest["channels"]]
    if is_rgb:
        display_channels.append("Gray")
    return {
        "path": str(source),
        "name": source.name,
        "format": "svs" if suffix.endswith(".svs") else "ome-tiff",
        "series": series_payload,
        "default_series": default_series,
        "width": int(largest["width"]),
        "height": int(largest["height"]),
        "levels": largest["levels"],
        "channels": display_channels,
        "pixel_size_x_um": pixel_x,
        "pixel_size_y_um": pixel_y,
        "image_kind": "intensity",
        "is_rgb": is_rgb,
        "warnings": warnings,
        "source_signature": _source_signature(source),
    }


def _matching_multiplex_if_metadata(source: Path) -> dict[str, Any]:
    """Read only a sibling YAML that explicitly names this exact image."""
    import yaml

    for candidate in source.parent.glob("*MultiplexIF_OmicsLayer.yaml"):
        if candidate.name.startswith("._") or candidate.stat().st_size > 2 * 1024 * 1024:
            continue
        try:
            metadata = yaml.safe_load(candidate.read_text(encoding="utf-8"))
            layer = metadata.get("MultiplexIF", {}) if isinstance(metadata, dict) else {}
            reference = layer.get("reference_image", {})
            if Path(str(reference.get("relative_image_path", ""))).name != source.name:
                continue
            scale = reference.get("physical_scale", {})
            pixels = scale.get("pixel_size", {})
            x = float(pixels.get("x"))
            y = float(pixels.get("y"))
            size = x if x > 0 and y > 0 and abs(x - y) < max(x, y) * 1e-3 else None
            names = [str(item.get("name", "")) for item in layer.get("channels", [])]
            return {"pixel_size": size, "channels": names}
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
            continue
    return {}


def add_linked_layer(store, body: dict[str, Any]) -> dict[str, Any]:
    if str(body.get("storage_mode", "linked")) != "linked":
        raise ValueError("This build currently supports linked microscopy images; choose Linked storage")
    inspection = inspect_source(str(body.get("path", "")))
    selected_index = int(body.get("series", inspection["default_series"]))
    selected = next((item for item in inspection["series"] if item["index"] == selected_index), None)
    if selected is None:
        raise ValueError(f"No microscopy series {selected_index}")
    digest = hashlib.blake2b(
        f"{inspection['path']}:{selected_index}".encode(), digest_size=6
    ).hexdigest()
    layer = {
        "id": digest,
        "name": str(body.get("name") or Path(inspection["path"]).stem),
        "format": inspection["format"],
        "storage_mode": "linked",
        "source_path": inspection["path"],
        "source_signature": inspection["source_signature"],
        "series": inspection["series"],
        "selection": {
            "series": selected_index,
            "t_index": int(body.get("t_index", 0)),
            "z_mode": str(body.get("z_mode", "max")),
            "z_index": int(body.get("z_index", 0)),
        },
        "width": int(selected["width"]),
        "height": int(selected["height"]),
        "levels": selected["levels"],
        "channels": inspection["channels"],
        "channel_meta": selected["channels"],
        "default_channel": "composite" if inspection["is_rgb"] else inspection["channels"][0],
        "pixel_size_x_um": body.get("pixel_size_x_um", selected.get("pixel_size_x_um")),
        "pixel_size_y_um": body.get("pixel_size_y_um", selected.get("pixel_size_y_um")),
        "image_kind": str(body.get("image_kind", inspection["image_kind"])),
        "is_rgb": bool(inspection["is_rgb"]),
        "registered": False,
        "registration_revision": 0,
        "registration": None,
        "features_stale": False,
        "warnings": inspection["warnings"],
    }
    catalog = _catalog(store)
    catalog["layers"] = [item for item in catalog.get("layers", []) if item.get("id") != digest]
    catalog["layers"].append(layer)
    store.persist_attrs()
    return _display_layer(layer, store)


def register_layer(store, layer_id: str, body: dict[str, Any]) -> dict[str, float]:
    layer = _layer(store, layer_id)
    method = str(body.get("method", "manual"))
    metrics: dict[str, float] = {}
    thin_plate_spline = None
    if method == "manual":
        affine = np.asarray(body.get("affine"), dtype=float)
        if affine.shape != (3, 3) or not np.isfinite(affine).all():
            raise ValueError("Manual registration requires a finite 3 x 3 affine matrix")
        if abs(float(np.linalg.det(affine[:2, :2]))) < 1e-12:
            raise ValueError("Manual affine is singular")
    else:
        source = np.asarray(body.get("source_points_px", []), dtype=float)
        target = np.asarray(body.get("target_points", []), dtype=float)
        if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 2:
            raise ValueError("Registration landmarks must be matching N x 2 arrays")
        if method == "affine":
            from mechscape.align.landmark import fit_affine, landmark_residuals

            affine = fit_affine(source, target, model="affine")
            metrics.update(landmark_residuals(affine, source, target))
        elif method == "tps":
            from mechscape.align.landmark import fit_tps

            smoothing = float(body.get("smoothing", 1.0))
            model = fit_tps(source, target, smoothing=smoothing)
            affine = np.asarray(model.affine_part)
            thin_plate_spline = {
                "type": "thin_plate_spline",
                "src": source.tolist(),
                "dst": target.tolist(),
                "smoothing": smoothing,
            }
        else:
            raise ValueError("Registration method must be manual, affine, or tps")
    determinant = float(np.linalg.det(np.asarray(affine)[:2, :2]))
    metrics.setdefault("jacobian_det_mean", determinant)
    metrics.setdefault("n_landmarks", float(len(body.get("source_points_px", []))))
    revision = int(layer.get("registration_revision", 0)) + 1
    layer.update(
        registered=True,
        registration_revision=revision,
        registration={
            "method": method,
            "affine": np.asarray(affine, dtype=float).tolist(),
            "thin_plate_spline": thin_plate_spline,
            "source_points_px": body.get("source_points_px", []),
            "target_points_um": body.get("target_points", []),
            "target_kind": str(body.get("target_kind", "mechanomics")),
            "target_layer_id": body.get("target_layer_id"),
            "target_revision": body.get("target_revision"),
            "metrics": metrics,
            "stale": False,
        },
    )
    store.persist_attrs()
    return metrics


def auto_registration_preflight(store, layer_id: str) -> dict[str, Any]:
    """Validate a microscopy layer before queuing an automatic run."""
    layer = _layer(store, layer_id)
    display = _display_layer(layer, store)
    if display["offline"]:
        raise FileNotFoundError(f"Linked microscopy source is offline: {layer.get('source_path')}")
    if display["source_changed"]:
        raise RuntimeError("Linked microscopy source changed; relink it before registering")
    if not layer.get("registered") or not isinstance(layer.get("registration"), dict):
        raise ValueError(
            "Automatic registration needs a coarse alignment. Use Manual affine first."
        )
    if layer["registration"].get("stale"):
        raise ValueError("The current microscopy registration is stale; re-register it first")
    return layer


def apply_auto_registration(
    store,
    layer_id: str,
    candidate: dict[str, Any],
    variant_name: str,
) -> dict[str, Any]:
    """Atomically commit one previously generated automatic candidate."""
    from mechscape.align.auto_registration import PROVIDER_ID, target_revision

    layer = auto_registration_preflight(store, layer_id)
    if candidate.get("provider_id") != PROVIDER_ID:
        raise ValueError("The automatic registration candidate uses an unsupported provider")
    if candidate.get("source_signature") != layer.get("source_signature", {}):
        raise RuntimeError("The microscopy source changed after the registration preview was created")
    if int(candidate.get("initial_registration_revision", -1)) != int(
        layer.get("registration_revision", 0)
    ):
        raise RuntimeError(
            "The microscopy registration changed after this preview was created; run automatic registration again"
        )
    if candidate.get("target_revision") != target_revision(store):
        raise RuntimeError(
            "The BF tissue target changed after this preview was created; run automatic registration again"
        )
    variants = candidate.get("variants", {})
    if variant_name not in ("affine", "deformable") or variant_name not in variants:
        raise ValueError(f"Automatic registration result {variant_name!r} is unavailable")
    variant = variants[variant_name]
    affine = np.asarray(variant.get("affine"), dtype=float)
    if affine.shape != (3, 3) or not np.isfinite(affine).all():
        raise ValueError("Automatic registration candidate has an invalid affine transform")
    tps = variant.get("thin_plate_spline")
    if tps is not None:
        source = np.asarray(tps.get("src", []), dtype=float)
        target = np.asarray(tps.get("dst", []), dtype=float)
        if source.shape != target.shape or source.ndim != 2 or source.shape[1:] != (2,):
            raise ValueError("Automatic registration candidate has invalid TPS controls")
        if len(source) < 3 or len(source) > 64 or not np.isfinite(source).all() or not np.isfinite(target).all():
            raise ValueError("Automatic registration candidate has unsafe TPS controls")

    previous = deepcopy(layer.get("registration"))
    history = list(layer.get("registration_history", []))
    if previous:
        history.append(
            {
                "registration_revision": int(layer.get("registration_revision", 0)),
                "replaced_at": time.time(),
                "registration": previous,
            }
        )
    revision = int(layer.get("registration_revision", 0)) + 1
    metrics = {
        "baseline": candidate.get("baseline_metrics", {}),
        variant_name: variant.get("metrics", {}),
    }
    layer.update(
        registered=True,
        registration_revision=revision,
        registration_history=history[-20:],
        features_stale=True,
        registration={
            "method": "auto",
            "affine": affine.tolist(),
            "thin_plate_spline": tps,
            "source_points_px": tps.get("src", []) if isinstance(tps, dict) else [],
            "target_points_um": tps.get("dst", []) if isinstance(tps, dict) else [],
            "target_kind": "tissue",
            "target_layer_id": None,
            "target_revision": candidate.get("target_revision"),
            "initial_registration_revision": candidate.get("initial_registration_revision"),
            "provider_id": candidate.get("provider_id"),
            "algorithm_version": candidate.get("algorithm_version"),
            "source_signature": candidate.get("source_signature", {}),
            "selected_variant": variant_name,
            "metrics": metrics,
            "warnings": list(candidate.get("warnings", [])),
            "created_at": time.time(),
            "stale": False,
        },
    )
    store.persist_attrs()
    return _display_layer(layer, store)


def relink_layer(store, layer_id: str, path: str | Path) -> dict[str, Any]:
    layer = _layer(store, layer_id)
    source = Path(path).expanduser().resolve()
    inspection = inspect_source(source)
    if inspection["format"] != layer.get("format"):
        raise ValueError("Replacement image format does not match the linked layer")
    layer["source_path"] = str(source)
    layer["source_signature"] = inspection["source_signature"]
    layer["warnings"] = inspection["warnings"]
    store.persist_attrs()
    _render_tile_cached.cache_clear()
    return _display_layer(layer, store)


def remove_layer(store, layer_id: str) -> None:
    catalog = _catalog(store)
    before = len(catalog.get("layers", []))
    catalog["layers"] = [item for item in catalog.get("layers", []) if item.get("id") != layer_id]
    if len(catalog["layers"]) == before:
        raise LookupError(f"No microscopy layer named {layer_id!r}")
    store.persist_attrs()
    _render_tile_cached.cache_clear()


def render_tile(
    store,
    layer_id: str,
    z: int,
    x: int,
    y: int,
    channel: str,
    low: float,
    high: float,
    palette: str,
    gamma: float,
) -> bytes:
    layer = _layer(store, layer_id)
    display = _display_layer(layer, store)
    if display["offline"]:
        raise FileNotFoundError(f"Linked microscopy source is offline: {layer.get('source_path')}")
    if display["source_changed"]:
        raise RuntimeError("Linked microscopy source changed; relink it before displaying tiles")
    if z < 0 or z > display["max_zoom"]:
        raise ValueError(f"Tile zoom must be between 0 and {display['max_zoom']}")
    count = 2**z
    if x < 0 or y < 0 or x >= count or y >= count:
        raise ValueError("Tile coordinates are outside the image")
    signature = layer.get("source_signature", {})
    return _render_tile_cached(
        str(_resolved_source_path(layer, store)),
        int(signature.get("size", 0)),
        int(signature.get("mtime_ns", 0)),
        int(layer.get("selection", {}).get("series", 0)),
        int(layer["width"]),
        int(layer["height"]),
        z,
        x,
        y,
        channel,
        float(low),
        float(high),
        palette,
        float(gamma),
        bool(layer.get("is_rgb")),
        tuple(str(item) for item in layer.get("channels", [])),
    )


def registration_overview(
    layer: dict[str, Any], *, max_dimension: int = 2048, store=None
) -> tuple[np.ndarray, np.ndarray]:
    """Read a bounded microscopy overview for automatic registration.

    Returns ``(pixels, overview_px_to_full_px)``.  For pyramidal sources the
    smallest useful stored level is decoded, so a registration run never
    materializes the full-resolution SVS.  The returned transform keeps all
    registration math in the source image's canonical full-resolution pixels.
    """
    display = _display_layer(layer, store)
    if display["offline"]:
        raise FileNotFoundError(f"Linked microscopy source is offline: {layer.get('source_path')}")
    if display["source_changed"]:
        raise RuntimeError("Linked microscopy source changed; relink it before registering")
    if max_dimension < 256:
        raise ValueError("Registration overview dimension must be at least 256 pixels")

    import tifffile
    import zarr

    source_path = str(_resolved_source_path(layer, store))
    series_index = int(layer.get("selection", {}).get("series", 0))
    full_width = int(layer["width"])
    full_height = int(layer["height"])
    with tifffile.TiffFile(source_path) as tif:
        series = tif.series[series_index]
        levels = list(series.levels)
        # Prefer the lowest-resolution stored level that is still at least the
        # requested registration size.  If every level is smaller, use the
        # largest of those small levels rather than level zero.
        level_shapes = []
        for index, candidate in enumerate(levels):
            axes = str(candidate.axes)
            level_shapes.append(
                (
                    index,
                    int(candidate.shape[axes.index("X")]),
                    int(candidate.shape[axes.index("Y")]),
                )
            )
        large_enough = [item for item in level_shapes if max(item[1], item[2]) >= max_dimension]
        if large_enough:
            level_index, level_width, level_height = min(
                large_enough, key=lambda item: max(item[1], item[2])
            )
        else:
            level_index, level_width, level_height = max(
                level_shapes, key=lambda item: max(item[1], item[2])
            )
        level = levels[level_index]
        axes = str(level.axes)
        zarr_store = series.aszarr(level=level_index)
        try:
            array = zarr.open(zarr_store, mode="r")
            selection: list[Any] = []
            kept_axes: list[str] = []
            settings = layer.get("selection", {})
            for axis, size in zip(axes, array.shape):
                if axis in ("Y", "X", "S", "C"):
                    selection.append(slice(None))
                    kept_axes.append(axis)
                elif axis == "T":
                    selection.append(min(max(int(settings.get("t_index", 0)), 0), int(size) - 1))
                elif axis == "Z":
                    selection.append(min(max(int(settings.get("z_index", 0)), 0), int(size) - 1))
                else:
                    selection.append(0)
            data = np.asarray(array[tuple(selection)])
        finally:
            close = getattr(zarr_store, "close", None)
            if close:
                close()

    remaining_axes = "".join(kept_axes)
    y_axis, x_axis = remaining_axes.index("Y"), remaining_axes.index("X")
    if data.ndim == 2:
        data = np.moveaxis(data, (y_axis, x_axis), (0, 1))
    else:
        channel_axis = next(
            (index for index, axis in enumerate(remaining_axes) if axis in ("S", "C")),
            None,
        )
        if channel_axis is None:
            data = np.moveaxis(data, (y_axis, x_axis), (0, 1))
            data = np.asarray(data[..., 0])
        else:
            data = np.moveaxis(data, (y_axis, x_axis, channel_axis), (0, 1, 2))
            if data.shape[-1] > 3:
                data = data[..., :3]

    source_height, source_width = data.shape[:2]
    factor = min(1.0, float(max_dimension) / max(source_height, source_width))
    output_height = max(8, int(round(source_height * factor)))
    output_width = max(8, int(round(source_width * factor)))
    if (output_height, output_width) != (source_height, source_width):
        if data.dtype == np.uint8 and (
            data.ndim == 2 or (data.ndim == 3 and data.shape[-1] in (1, 3, 4))
        ):
            from PIL import Image

            source = data[..., 0] if data.ndim == 3 and data.shape[-1] == 1 else data
            data = np.asarray(
                Image.fromarray(source).resize(
                    (output_width, output_height), resample=Image.Resampling.LANCZOS
                )
            ).copy()
            if source.ndim == 2 and len(remaining_axes) == 3:
                data = data[..., None]
        else:
            from skimage.transform import resize

            data = resize(
                data,
                (output_height, output_width) + data.shape[2:],
                order=1,
                preserve_range=True,
                anti_aliasing=True,
            ).astype(data.dtype, copy=False)
    overview_to_full = np.array(
        [
            [full_width / output_width, 0.0, 0.0],
            [0.0, full_height / output_height, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=float,
    )
    return np.asarray(data), overview_to_full


@lru_cache(maxsize=384)
def _render_tile_cached(
    source_path: str,
    _size: int,
    _mtime_ns: int,
    series_index: int,
    full_width: int,
    full_height: int,
    z: int,
    tile_x: int,
    tile_y: int,
    channel: str,
    low: float,
    high: float,
    palette: str,
    gamma: float,
    is_rgb: bool,
    channels: tuple[str, ...],
) -> bytes:
    import tifffile
    import zarr
    from PIL import Image

    count = 2**z
    source_x0 = tile_x * full_width / count
    source_x1 = (tile_x + 1) * full_width / count
    source_y0 = tile_y * full_height / count
    source_y1 = (tile_y + 1) * full_height / count
    requested_downsample = max((source_x1 - source_x0) / TILE_SIZE, (source_y1 - source_y0) / TILE_SIZE)

    with tifffile.TiffFile(source_path) as tif:
        series = tif.series[series_index]
        levels = list(series.levels)
        level_index = 0
        for index, candidate in enumerate(levels):
            axes = str(candidate.axes)
            candidate_width = int(candidate.shape[axes.index("X")])
            candidate_height = int(candidate.shape[axes.index("Y")])
            downsample = max(full_width / candidate_width, full_height / candidate_height)
            if downsample <= requested_downsample * 1.25:
                level_index = index
        level = levels[level_index]
        axes = str(level.axes)
        level_width = int(level.shape[axes.index("X")])
        level_height = int(level.shape[axes.index("Y")])
        x0 = max(0, min(level_width - 1, int(math.floor(source_x0 * level_width / full_width))))
        x1 = max(x0 + 1, min(level_width, int(math.ceil(source_x1 * level_width / full_width))))
        y0 = max(0, min(level_height - 1, int(math.floor(source_y0 * level_height / full_height))))
        y1 = max(y0 + 1, min(level_height, int(math.ceil(source_y1 * level_height / full_height))))
        # Asking ``levels[0]`` for an aszarr store on a pyramidal TIFF can
        # return the whole pyramid as a Zarr group.  Request the chosen level
        # from the parent series explicitly so every zoom resolves to an array,
        # including the full-resolution base level.
        store = series.aszarr(level=level_index)
        try:
            array = zarr.open(store, mode="r")
            selection: list[Any] = []
            for axis, size in zip(axes, array.shape):
                if axis == "Y":
                    selection.append(slice(y0, y1))
                elif axis == "X":
                    selection.append(slice(x0, x1))
                elif axis in ("S", "C"):
                    selection.append(slice(None))
                else:
                    selection.append(0 if size else slice(None))
            data = np.asarray(array[tuple(selection)])
        finally:
            close = getattr(store, "close", None)
            if close:
                close()

    remaining_axes = "".join(axis for axis in axes if axis in "YXSC")
    if data.ndim == 3 and remaining_axes[:2] != "YX":
        y_axis = remaining_axes.index("Y")
        x_axis = remaining_axes.index("X")
        channel_axis = next(index for index, axis in enumerate(remaining_axes) if axis in "SC")
        data = np.moveaxis(data, (y_axis, x_axis, channel_axis), (0, 1, 2))
    elif data.ndim == 2 and remaining_axes != "YX":
        data = np.moveaxis(data, (remaining_axes.index("Y"), remaining_axes.index("X")), (0, 1))

    if is_rgb and data.ndim == 3:
        rgb = data[..., :3]
        if channel.lower() != "composite":
            if channel == "Gray":
                scalar = np.mean(rgb.astype(float), axis=-1)
            else:
                try:
                    scalar = rgb[..., channels.index(channel)]
                except ValueError as exc:
                    raise ValueError(f"Microscopy channel {channel!r} is unavailable") from exc
            rgb = _color_scalar(scalar, low, high, palette, gamma)
        elif rgb.dtype != np.uint8:
            rgb = _normalize_rgb(rgb, low, high, gamma)
        else:
            rgb = np.asarray(rgb, dtype=np.uint8)
    else:
        scalar = data[..., 0] if data.ndim == 3 else data
        rgb = _color_scalar(scalar, low, high, palette, gamma)
    image = Image.fromarray(rgb, mode="RGB").resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _limits(data: np.ndarray, low: float, high: float) -> tuple[float, float]:
    finite = np.asarray(data, dtype=float)
    finite = finite[np.isfinite(finite)]
    if not finite.size:
        return 0.0, 1.0
    lo, hi = np.percentile(finite, [low, high])
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        lo, hi = float(np.min(finite)), float(np.max(finite))
    return (float(lo), float(hi if hi > lo else lo + 1.0))


def _normalize_rgb(data: np.ndarray, low: float, high: float, gamma: float) -> np.ndarray:
    lo, hi = _limits(data, low, high)
    normalized = np.clip((np.asarray(data, dtype=float) - lo) / (hi - lo), 0, 1)
    normalized = normalized ** (1.0 / max(gamma, 1e-6))
    return np.asarray(normalized * 255, dtype=np.uint8)


def _color_scalar(data: np.ndarray, low: float, high: float, palette: str, gamma: float) -> np.ndarray:
    lo, hi = _limits(data, low, high)
    normalized = np.clip((np.asarray(data, dtype=float) - lo) / (hi - lo), 0, 1)
    normalized = normalized ** (1.0 / max(gamma, 1e-6))
    if palette == "gray":
        gray = np.asarray(normalized * 255, dtype=np.uint8)
        return np.stack([gray, gray, gray], axis=-1)
    try:
        from matplotlib import colormaps

        return np.asarray(colormaps.get_cmap(palette)(normalized)[..., :3] * 255, dtype=np.uint8)
    except Exception:
        gray = np.asarray(normalized * 255, dtype=np.uint8)
        return np.stack([gray, gray, gray], axis=-1)
