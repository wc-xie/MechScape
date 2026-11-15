"""Spatial interpolation plugin for Explore.

The plugin turns one channel from one scan collection into a compact derived
float32 raster.  It never changes ``tables['mech']`` and deliberately masks
pixels beyond the requested support radius so disconnected acquisitions are
not silently bridged.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol

import numpy as np
from scipy.spatial import cKDTree
from spatialdata.transformations import get_transformation

from mechscape import COORD_STAGE_UM
from mechscape.science.spatial import pixel_to_stage_um
from mechscape.application.legacy_state import observation_matrix


INTERPOLATION_PROVIDER_ID = "spatial_interpolation_v1"
ALGORITHM_VERSION = "1.0.0"
CATALOG_KEY = "interpolation_catalog"
CATALOG_VERSION = "1.0"
MAX_DIMENSION = 2048
MAX_PIXELS = 2_000_000


ProgressCallback = Callable[[str, float, str], None]
CancelCallback = Callable[[], bool]


class SpatialInterpolationProvider(Protocol):
    provider_id: str
    display_name: str
    description: str

    def available(self) -> tuple[bool, str]: ...

    def run(
        self,
        store,
        request: dict[str, Any],
        *,
        progress: ProgressCallback,
        cancelled: CancelCallback,
    ) -> dict[str, Any]: ...


_PROVIDERS: dict[str, SpatialInterpolationProvider] = {}


def register_provider(provider: SpatialInterpolationProvider) -> None:
    _PROVIDERS[provider.provider_id] = provider


def get_provider(provider_id: str) -> SpatialInterpolationProvider:
    try:
        return _PROVIDERS[provider_id]
    except KeyError as exc:
        raise LookupError(f"No Explore interpolation provider named {provider_id!r}") from exc


def provider_catalog() -> list[dict[str, Any]]:
    result = []
    for provider in _PROVIDERS.values():
        available, reason = provider.available()
        result.append({
            "id": provider.provider_id,
            "name": provider.display_name,
            "description": provider.description,
            "version": ALGORITHM_VERSION,
            "available": available,
            "unavailable_reason": reason,
            "methods": [
                {
                    "id": "idw",
                    "name": "Inverse-distance weighted",
                    "description": "Smooth local interpolation with distance-limited support.",
                },
                {
                    "id": "nearest",
                    "name": "Nearest neighbor",
                    "description": "Preserves measured values and sharp collection boundaries.",
                },
                {
                    "id": "gaussian",
                    "name": "Gaussian kernel",
                    "description": "Smooth local surface using a distance-decaying Gaussian kernel.",
                },
            ],
            "defaults": {
                "method": "idw", "neighbors": 8, "power": 2.0,
                "pixel_size_um": None, "max_distance_um": None,
            },
        })
    return result


def _catalog(store) -> dict[str, Any]:
    catalog = store.manifest.setdefault(
        CATALOG_KEY, {"schema_version": CATALOG_VERSION, "layers": []}
    )
    catalog.setdefault("schema_version", CATALOG_VERSION)
    catalog.setdefault("layers", [])
    return catalog


def run_interpolation(
    store,
    request: dict[str, Any],
    *,
    progress: Optional[ProgressCallback] = None,
    cancelled: Optional[CancelCallback] = None,
) -> dict[str, Any]:
    provider_id = str(request.get("provider_id") or INTERPOLATION_PROVIDER_ID)
    provider = get_provider(provider_id)
    available, reason = provider.available()
    if not available:
        raise RuntimeError(reason or f"Interpolation provider {provider_id!r} is unavailable")
    return provider.run(
        store,
        request,
        progress=progress or (lambda *_args: None),
        cancelled=cancelled or (lambda: False),
    )


@dataclass
class LocalSpatialInterpolationProvider:
    provider_id: str = INTERPOLATION_PROVIDER_ID
    display_name: str = "Spatial interpolation"
    description: str = (
        "Create a distance-limited spatial surface from one AFM scan collection "
        "without modifying the measured niches."
    )

    def available(self) -> tuple[bool, str]:
        return True, ""

    def run(
        self,
        store,
        request: dict[str, Any],
        *,
        progress: ProgressCallback,
        cancelled: CancelCallback,
    ) -> dict[str, Any]:
        if "mech" not in store.sdata.tables:
            raise ValueError("Spatial interpolation requires imported measurement niches")
        from mechscape.application.processing.features import parameter_table
        adata = parameter_table(store)
        collection_id = str(request.get("collection_id", "")).strip()
        quantity = str(request.get("quantity", "")).strip()
        method = str(request.get("method", "idw")).strip().lower()
        if method not in {"idw", "nearest", "gaussian"}:
            raise ValueError("Interpolation method must be idw, nearest, or gaussian")
        if not collection_id:
            raise ValueError("Choose one scan collection to interpolate")
        collections = store.manifest.get("scan_catalog", {}).get("collections", [])
        collection = next((item for item in collections if str(item.get("id")) == collection_id), None)
        if collection is None:
            raise LookupError(f"No scan collection named {collection_id!r}")
        if quantity not in adata.var_names:
            raise ValueError(f"Channel {quantity!r} is unavailable")

        frequency_hz = request.get("frequency_hz")
        frequency_hz = None if frequency_hz in (None, "") else float(frequency_hz)
        variable = adata.var.loc[quantity]
        frequency_dependent = bool(variable.get("frequency_dependent", False))
        if frequency_dependent and frequency_hz is None:
            available = ", ".join(
                f"{float(value):g}" for value in collection.get("frequencies_hz", [])
            ) or "none"
            raise ValueError(
                f"Channel {quantity!r} requires a frequency; available frequencies: {available}"
            )
        if not frequency_dependent:
            frequency_hz = None

        if "collection_id" not in adata.obs:
            raise ValueError("This legacy project does not contain scan collection identifiers")
        mask = adata.obs["collection_id"].astype(str).to_numpy() == collection_id
        from mechscape.io.workspace import excluded_niche_ids
        mask &= ~adata.obs["niche_id"].astype(str).isin(excluded_niche_ids(store.path)).to_numpy()
        coordinates = np.asarray(adata.obsm["spatial"], dtype=float)[mask, :2]
        values = observation_matrix(adata, [quantity], frequency_hz)[mask, 0]
        feature_set = adata.uns.get("mechanical_feature_set", {})
        feature_index = next((i for i, feature in enumerate(feature_set.get("features", [])) if feature["id"] == quantity), None)
        if feature_index is not None:
            values = values.copy()
            values[adata.uns["mechanical_feature_quality"][mask, feature_index] != 3] = np.nan
        finite = np.isfinite(coordinates).all(axis=1) & np.isfinite(values)
        coordinates = coordinates[finite]
        values = values[finite]
        if len(values) < 2:
            raise ValueError("At least two finite measurements are required for interpolation")
        if cancelled():
            raise InterruptedError("Spatial interpolation was cancelled")
        progress("prepare", 0.1, f"Preparing {len(values):,} measured pixels")

        coordinates, values = _merge_duplicate_coordinates(coordinates, values)
        min_x, min_y = np.nanmin(coordinates, axis=0)
        max_x, max_y = np.nanmax(coordinates, axis=0)
        span_x, span_y = max_x - min_x, max_y - min_y
        if span_x <= 0 or span_y <= 0:
            raise ValueError("Interpolation points must span both X and Y")

        measured_sampling = _collection_sampling(collection, adata.obs.loc[mask])
        requested_pixel = request.get("pixel_size_um")
        pixel_size = float(requested_pixel) if requested_pixel not in (None, "", 0) else measured_sampling
        if not math.isfinite(pixel_size) or pixel_size <= 0:
            raise ValueError("Interpolation pixel size must be a positive number")
        pixel_size, width, height, resolution_warning = _bounded_grid(
            float(min_x), float(max_x), float(min_y), float(max_y), pixel_size
        )

        max_distance_raw = request.get("max_distance_um")
        max_distance = (
            float(max_distance_raw)
            if max_distance_raw not in (None, "", 0)
            else measured_sampling * 3.0
        )
        if not math.isfinite(max_distance) or max_distance <= 0:
            raise ValueError("Maximum interpolation distance must be positive")
        neighbors = int(request.get("neighbors", 8))
        if not 1 <= neighbors <= 64:
            raise ValueError("Neighbor count must be between 1 and 64")
        power = float(request.get("power", 2.0))
        if not 0.25 <= power <= 8:
            raise ValueError("IDW power must be between 0.25 and 8")

        progress("index", 0.2, "Building the spatial neighbor index")
        tree = cKDTree(coordinates)
        output = np.full((height, width), np.nan, dtype="float32")
        x_values = min_x + np.arange(width, dtype=float) * pixel_size
        total = width * height
        chunk_rows = max(1, min(height, 200_000 // max(width, 1)))
        query_k = 1 if method == "nearest" else min(neighbors, len(values))
        for row_start in range(0, height, chunk_rows):
            if cancelled():
                raise InterruptedError("Spatial interpolation was cancelled")
            row_stop = min(height, row_start + chunk_rows)
            y_values = min_y + np.arange(row_start, row_stop, dtype=float) * pixel_size
            xx, yy = np.meshgrid(x_values, y_values)
            query = np.column_stack([xx.ravel(), yy.ravel()])
            distances, indices = tree.query(
                query, k=query_k, distance_upper_bound=max_distance, workers=-1
            )
            interpolated = _interpolate_values(
                values, distances, indices, method=method, power=power,
                bandwidth=max(measured_sampling, pixel_size),
            )
            output[row_start:row_stop] = interpolated.reshape(row_stop - row_start, width)
            completed = row_stop * width
            progress(
                "interpolate", 0.2 + 0.68 * completed / total,
                f"Interpolating {completed:,} / {total:,} pixels",
            )

        valid_pixels = int(np.isfinite(output).sum())
        if not valid_pixels:
            raise ValueError(
                "No output pixels have measurement support; increase the maximum distance"
            )
        source_signature = _source_signature(coordinates, values, request, pixel_size)
        layer_id = f"interp_{source_signature[:12]}"
        element = f"interpolation_{layer_id}"
        label = str(variable.get("quantity", quantity)).strip() or _humanize(quantity)
        unit = str(variable.get("unit", "")).strip()
        name = str(request.get("name", "")).strip() or _default_name(
            str(collection.get("label", collection_id)), label, frequency_hz
        )
        warnings = [resolution_warning] if resolution_warning else []
        transform = pixel_to_stage_um(pixel_size, float(min_x), float(min_y))
        progress("store", 0.92, "Saving the compact derived layer")
        store.put_qi_image(
            output[np.newaxis, ...], name=element, transformation=transform
        )
        layer = {
            "id": layer_id,
            "name": name,
            "element": element,
            "provider_id": self.provider_id,
            "algorithm_version": ALGORITHM_VERSION,
            "collection_id": collection_id,
            "collection_label": str(collection.get("label", collection_id)),
            "quantity": quantity,
            "feature_reference": {"feature_set_id": feature_set["id"], "feature_set_hash": feature_set["content_hash"],
                                  "feature_id": quantity} if feature_index is not None else None,
            "label": label,
            "unit": unit,
            "frequency_hz": frequency_hz,
            "method": method,
            "pixel_size_um": pixel_size,
            "width": width,
            "height": height,
            "bounds_um": {
                "min_x": float(min_x), "max_x": float(min_x + width * pixel_size),
                "min_y": float(min_y), "max_y": float(min_y + height * pixel_size),
            },
            "source_points": int(len(values)),
            "valid_pixels": valid_pixels,
            "coverage_fraction": float(valid_pixels / output.size),
            "parameters": {
                "neighbors": neighbors, "power": power,
                "max_distance_um": max_distance,
                "requested_pixel_size_um": (
                    None if requested_pixel in (None, "", 0) else float(requested_pixel)
                ),
            },
            "source_signature": source_signature,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "warnings": warnings,
        }
        catalog = _catalog(store)
        catalog["layers"] = [
            item for item in catalog["layers"] if str(item.get("id")) != layer_id
        ] + [layer]
        store.persist_attrs()
        store.ensure_interpolation_registered_transforms()
        progress("complete", 1.0, "Interpolation layer ready")
        return layer


def _merge_duplicate_coordinates(
    coordinates: np.ndarray, values: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    unique, inverse = np.unique(coordinates, axis=0, return_inverse=True)
    if len(unique) == len(coordinates):
        return coordinates, values
    sums = np.bincount(inverse, weights=values, minlength=len(unique))
    counts = np.bincount(inverse, minlength=len(unique))
    return unique, sums / np.maximum(counts, 1)


def _collection_sampling(collection: dict[str, Any], observations) -> float:
    candidates = [
        float(collection.get("sampling_x_um", 0) or 0),
        float(collection.get("sampling_y_um", 0) or 0),
    ]
    for column in ("sampling_x_um", "sampling_y_um"):
        if column in observations:
            values = np.asarray(observations[column], dtype=float)
            values = values[np.isfinite(values) & (values > 0)]
            if values.size:
                candidates.append(float(np.nanmedian(values)))
    positive = [value for value in candidates if math.isfinite(value) and value > 0]
    return min(positive) if positive else 1.0


def _bounded_grid(
    min_x: float, max_x: float, min_y: float, max_y: float, pixel_size: float
) -> tuple[float, int, int, str]:
    span_x, span_y = max_x - min_x, max_y - min_y
    required = max(
        pixel_size,
        span_x / max(MAX_DIMENSION - 1, 1),
        span_y / max(MAX_DIMENSION - 1, 1),
        math.sqrt((span_x * span_y) / MAX_PIXELS),
    )
    warning = ""
    if required > pixel_size * (1 + 1e-9):
        warning = (
            f"Output resolution was adjusted from {pixel_size:g} to {required:g} µm "
            "to keep the Explore layer responsive."
        )
        pixel_size = required
    width = max(2, int(math.floor(span_x / pixel_size)) + 1)
    height = max(2, int(math.floor(span_y / pixel_size)) + 1)
    return float(pixel_size), width, height, warning


def _interpolate_values(
    values: np.ndarray,
    distances: np.ndarray,
    indices: np.ndarray,
    *,
    method: str,
    power: float,
    bandwidth: float,
) -> np.ndarray:
    distances = np.asarray(distances, dtype=float)
    indices = np.asarray(indices)
    if distances.ndim == 1:
        distances = distances[:, None]
        indices = indices[:, None]
    valid = np.isfinite(distances) & (indices < len(values))
    safe_indices = np.where(valid, indices, 0)
    sampled = values[safe_indices]
    if method == "nearest":
        return np.where(valid[:, 0], sampled[:, 0], np.nan)
    exact = valid & (distances <= 1e-12)
    has_exact = exact.any(axis=1)
    if method == "gaussian":
        weights = np.exp(-0.5 * (distances / max(bandwidth, 1e-12)) ** 2)
    else:
        weights = 1.0 / np.maximum(distances, 1e-12) ** power
    weights[~valid] = 0.0
    denominator = weights.sum(axis=1)
    result = np.full(len(distances), np.nan, dtype=float)
    supported = denominator > 0
    result[supported] = (
        (weights[supported] * sampled[supported]).sum(axis=1) / denominator[supported]
    )
    if has_exact.any():
        first_exact = exact.argmax(axis=1)
        rows = np.flatnonzero(has_exact)
        result[rows] = sampled[rows, first_exact[rows]]
    return result


def _source_signature(
    coordinates: np.ndarray,
    values: np.ndarray,
    request: dict[str, Any],
    pixel_size: float,
) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(coordinates, dtype="float64").tobytes())
    digest.update(np.asarray(values, dtype="float64").tobytes())
    settings = {
        key: request.get(key)
        for key in (
            "provider_id", "collection_id", "quantity", "frequency_hz", "method",
            "pixel_size_um", "neighbors", "power", "max_distance_um",
        )
    }
    settings["actual_pixel_size_um"] = pixel_size
    settings["version"] = ALGORITHM_VERSION
    digest.update(json.dumps(settings, sort_keys=True, default=str).encode())
    return digest.hexdigest()


def _default_name(collection: str, label: str, frequency_hz: Optional[float]) -> str:
    frequency = f" · {frequency_hz:g} Hz" if frequency_hz is not None else ""
    return f"{label}{frequency} — {collection}"


def _humanize(value: str) -> str:
    return value.replace("_", " ").title()


def interpolation_catalog_json(store, coord_system: str = COORD_STAGE_UM) -> dict[str, Any]:
    from mechscape.io.qi import image_corners

    catalog = _catalog(store)
    layers = []
    for source in catalog.get("layers", []):
        item = dict(source)
        item["corners"] = None
        element = source.get("element")
        item["available"] = bool(element and element in store.sdata.images)
        if item["available"]:
            try:
                transform = get_transformation(
                    store.sdata.images[element], to_coordinate_system=coord_system
                )
                item["corners"] = image_corners(
                    transform, int(source["width"]), int(source["height"])
                )
            except Exception:
                item["available"] = False
                item.setdefault("warnings", []).append(
                    f"Layer is unavailable in coordinate system {coord_system!r}."
                )
        layers.append(item)
    return {
        "schema_version": catalog.get("schema_version", CATALOG_VERSION),
        "layers": layers,
        "coordinate_system": coord_system,
    }


def interpolation_image_png(
    store,
    layer_id: str,
    *,
    low: float = 2.0,
    high: float = 98.0,
    palette: str = "viridis",
    coord_system: str = COORD_STAGE_UM,
) -> tuple[bytes, dict[str, Any]]:
    from PIL import Image
    from mechscape.io.qi import image_corners

    source = next(
        (item for item in _catalog(store).get("layers", []) if item.get("id") == layer_id),
        None,
    )
    if source is None:
        raise LookupError(f"No interpolation layer named {layer_id!r}")
    element = source.get("element")
    if not element or element not in store.sdata.images:
        raise LookupError(f"Stored interpolation image for {layer_id!r} is missing")
    image = store.sdata.images[element]
    node = image["scale0"]["image"] if hasattr(image, "keys") else image
    data = np.asarray(getattr(node, "data", node), dtype=float)
    scalar = data[0] if data.ndim == 3 else data
    finite = scalar[np.isfinite(scalar)]
    if not finite.size:
        raise ValueError("Interpolation layer contains no finite pixels")
    vmin, vmax = np.nanpercentile(finite, [low, high])
    if not np.isfinite(vmin) or not np.isfinite(vmax) or vmax <= vmin:
        vmin, vmax = float(np.nanmin(finite)), float(np.nanmax(finite))
    if vmax <= vmin:
        vmax = vmin + 1.0
    normalized = np.clip((scalar - vmin) / (vmax - vmin), 0.0, 1.0)
    try:
        from matplotlib import colormaps

        rgba = np.asarray(
            colormaps.get_cmap(palette)(np.nan_to_num(normalized, nan=0.0)) * 255,
            dtype="uint8",
        )
    except Exception:
        gray = np.asarray(np.nan_to_num(normalized, nan=0.0) * 255, dtype="uint8")
        rgba = np.stack([gray, gray, gray, np.full_like(gray, 255)], axis=-1)
    rgba[~np.isfinite(scalar), 3] = 0
    output = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(output, format="PNG")
    try:
        transform = get_transformation(image, to_coordinate_system=coord_system)
    except Exception as exc:
        raise ValueError(
            f"Interpolation layer {layer_id!r} is unavailable in coordinate system {coord_system!r}"
        ) from exc
    corners = image_corners(transform, int(source["width"]), int(source["height"]))
    return output.getvalue(), {
        "layer_id": layer_id,
        "name": source.get("name", layer_id),
        "quantity": source.get("quantity"),
        "label": source.get("label"),
        "unit": source.get("unit", ""),
        "frequency_hz": source.get("frequency_hz"),
        "method": source.get("method"),
        "width": int(source["width"]),
        "height": int(source["height"]),
        "pixel_size_um": float(source["pixel_size_um"]),
        "value_min": float(vmin),
        "value_max": float(vmax),
        "low_percentile": low,
        "high_percentile": high,
        "palette": palette,
        "corners": corners,
        "coordinate_system": coord_system,
        "coverage_fraction": float(source.get("coverage_fraction", 0.0)),
    }


def remove_interpolation(store, layer_id: str) -> None:
    catalog = _catalog(store)
    source = next(
        (item for item in catalog.get("layers", []) if item.get("id") == layer_id), None
    )
    if source is None:
        raise LookupError(f"No interpolation layer named {layer_id!r}")
    element = source.get("element")
    if element:
        store.delete_element(str(element))
    catalog["layers"] = [
        item for item in catalog.get("layers", []) if item.get("id") != layer_id
    ]
    store.persist_attrs()


register_provider(LocalSpatialInterpolationProvider())
