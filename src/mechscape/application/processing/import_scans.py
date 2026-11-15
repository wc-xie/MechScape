"""Import general multi-method AFM scan collections.

Every acquisition remains a compact spatial raster, while every grid cell is
also represented as an analysis observation in ``tables['mech']``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
from anndata import AnnData
from shapely.geometry import Point, Polygon

from mechscape.io.hashing import combined_hash, hash_config
from mechscape.models.channels import CHANNEL_VOCAB, to_canonical_unit
from mechscape.models.provenance import OpRecord
from mechscape.io.qi import (
    image_corners,
    qi_pixel_to_stage,
    read_embedded_qi_image,
    read_qi_image,
)
from mechscape.io.scans import (
    CATALOG_VERSION,
    ScanAcquisition,
    ScanCollection,
    discover_scan_collections,
    frequency_layer_key,
    local_to_stage,
    read_scan_pixels,
    scan_fingerprint,
    processed_tsv_issues,
)
from mechscape.io.store import MechStore
from mechscape.models.config import ImportScansConfig

OP_NAME = "import_scans"
OP_VERSION = "1.1.1"
ProgressCallback = Callable[[int, int, str, str], None]


@dataclass
class _PreparedScan:
    collection: ScanCollection
    acquisition: ScanAcquisition
    obs: pd.DataFrame
    coordinates: np.ndarray
    static: dict[str, np.ndarray]
    dynamic: dict[float, dict[str, np.ndarray]]
    units: dict[str, str]
    image_data: np.ndarray
    image_channels: list[dict[str, Any]]
    catalog_entry: dict[str, Any]


def import_scans(
    store: MechStore,
    cfg: ImportScansConfig,
    *,
    force: bool = False,
    qc: bool = True,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Import selected collections as raster images and pixel-level niches."""
    del qc
    if cfg.run_fitting:
        raise ValueError("Automatic curve fitting is not supported by import_scans")
    if cfg.require_processed and cfg.processed_dir is None:
        raise ValueError("Choose a processed TSV folder")
    discovery = discover_scan_collections(cfg.base_dir, processed_dir=cfg.processed_dir)
    selected = set(cfg.selected_collection_ids)
    collections = [
        collection for collection in discovery.collections
        if not selected or collection.id in selected
    ]
    if not collections:
        raise ValueError("No scan collections are selected for import")
    known = {collection.id for collection in discovery.collections}
    unknown = selected - known
    if unknown:
        raise ValueError(f"Unknown scan collections: {', '.join(sorted(unknown))}")
    if cfg.require_processed:
        issues = processed_tsv_issues(item for collection in collections for item in collection.acquisitions)
        if issues:
            raise ValueError("Invalid processed TSV import: " + "; ".join(issues[:10]))

    for collection in collections:
        override = cfg.collection_overrides.get(collection.id, {})
        if str(override.get("label", "")).strip():
            collection.label = str(override["label"]).strip()
        method = str(override.get("method", "")).strip()
        if method:
            if method not in {"qi", "microrheology", "force_map"}:
                raise ValueError(f"Unsupported scan method override: {method}")
            collection.method = method  # type: ignore[assignment]
            for acquisition in collection.acquisitions:
                acquisition.method = method  # type: ignore[assignment]

    content_hash = combined_hash(OP_VERSION, hash_config(cfg), scan_fingerprint(discovery))
    prior = _last_run(store)
    catalog = store.manifest.get("scan_catalog", {})
    expected_ids = {item.id for collection in collections for item in collection.acquisitions}
    if prior and prior.get("content_hash") == content_hash and not force:
        stored_ids = {item.get("id") for item in catalog.get("acquisitions", [])}
        elements = {item.get("element") for item in catalog.get("acquisitions", [])}
        if expected_ids == stored_ids and elements and all(name in store.sdata.images for name in elements):
            return {**prior.get("metrics", {}), "skipped": True}

    prepared: list[_PreparedScan] = []
    total = sum(len(collection.acquisitions) for collection in collections)
    current = 0
    for collection in collections:
        for acquisition in collection.acquisitions:
            current += 1
            if progress:
                progress(current, total, collection.id, acquisition.id)
            prepared.append(_prepare_scan(collection, acquisition, include_topography=cfg.include_topography))

    channel_names = sorted({name for item in prepared for name in (*item.static, *(q for bucket in item.dynamic.values() for q in bucket))})
    if not channel_names:
        channel_names = ["young_modulus"]
    units = _channel_units(prepared, channel_names)
    var = pd.DataFrame(
        {
            "quantity": [CHANNEL_VOCAB[name].quantity if name in CHANNEL_VOCAB else _humanize(name) for name in channel_names],
            "unit": [units.get(name, CHANNEL_VOCAB[name].canonical_unit if name in CHANNEL_VOCAB else "") for name in channel_names],
            "source": [CHANNEL_VOCAB[name].default_source if name in CHANNEL_VOCAB else "derived" for name in channel_names],
            "frequency_dependent": [any(name in bucket for item in prepared for bucket in item.dynamic.values()) for name in channel_names],
        },
        index=pd.Index(channel_names, name="channel"),
    )
    frequencies = sorted({frequency for item in prepared for frequency in item.dynamic})
    obs_frames: list[pd.DataFrame] = []
    coordinates: list[np.ndarray] = []
    X_blocks: list[np.ndarray] = []
    layer_blocks: dict[float, list[np.ndarray]] = {frequency: [] for frequency in frequencies}
    for item in prepared:
        count = len(item.obs)
        scalar = np.full((count, len(channel_names)), np.nan, dtype="float32")
        for column, name in enumerate(channel_names):
            values = item.static.get(name)
            if values is not None:
                scalar[:, column] = values
        X_blocks.append(scalar)
        for frequency in frequencies:
            block = np.full_like(scalar, np.nan)
            for column, name in enumerate(channel_names):
                values = item.dynamic.get(frequency, {}).get(name)
                if values is not None:
                    block[:, column] = values
            layer_blocks[frequency].append(block)
        dynamic_valid = np.zeros(count, dtype=bool)
        for bucket in item.dynamic.values():
            for values in bucket.values():
                dynamic_valid |= np.isfinite(values)
        item.obs["has_values"] = np.isfinite(scalar).any(axis=1) | dynamic_valid
        obs_frames.append(item.obs)
        coordinates.append(item.coordinates)

    obs = pd.concat(obs_frames, ignore_index=True)
    obs.index = obs["niche_id"].astype(str)
    adata = AnnData(X=np.vstack(X_blocks), obs=obs, var=var)
    adata.obsm["spatial"] = np.vstack(coordinates)
    adata.uns["coordinate_frame"] = "sample-surface"
    adata.uns["frequency_hz"] = [float(value) for value in frequencies]
    adata.uns["frequency_layers"] = {
        f"{float(value):g}": frequency_layer_key(value) for value in frequencies
    }
    adata.uns["scan_catalog_version"] = CATALOG_VERSION
    for frequency, blocks in layer_blocks.items():
        adata.layers[frequency_layer_key(frequency)] = np.vstack(blocks)

    site_shapes = gpd.GeoDataFrame(
        {
            "geometry": [Point(float(x), float(y)) for x, y in adata.obsm["spatial"]],
            "niche_id": obs["niche_id"].astype(str).to_numpy(),
            "cell_width_um": obs["sampling_x_um"].astype(float).to_numpy(),
            "cell_height_um": obs["sampling_y_um"].astype(float).to_numpy(),
            # SpatialData's point-shape model requires a radius even though
            # MechScape renders the full anisotropic cell from width/height.
            "radius": np.maximum(
                1e-6,
                np.minimum(
                    obs["sampling_x_um"].astype(float).to_numpy(),
                    obs["sampling_y_um"].astype(float).to_numpy(),
                ) / 2.0,
            ),
            "angle_rad": obs["scan_angle_rad"].astype(float).to_numpy(),
            "collection_id": obs["collection_id"].astype(str).to_numpy(),
        },
        geometry="geometry",
    )
    store.put_table(adata)
    store.put_site_shapes(site_shapes)

    old_elements = {
        str(item.get("element")) for item in catalog.get("acquisitions", [])
        if item.get("element")
    }
    acquisition_entries: list[dict[str, Any]] = []
    footprint_rows: list[dict[str, Any]] = []
    reused = 0
    for item in prepared:
        entry = item.catalog_entry
        element = str(entry["element"])
        transformation = None
        if item.acquisition.positioned:
            transformation = qi_pixel_to_stage(
                item.acquisition.metadata,
                item.acquisition.grid_x,
                item.acquisition.grid_y,
            )
            corners = image_corners(
                transformation,
                item.acquisition.grid_x,
                item.acquisition.grid_y,
            )
            entry["corners_stage_um"] = corners
            footprint_rows.append({
                "geometry": Polygon(corners),
                "scan_id": item.acquisition.id,
                "collection_id": item.collection.id,
                "method": item.collection.method,
                "source_label": item.collection.source_label,
            })
        if element in store.sdata.images and not force:
            reused += 1
        else:
            store.put_scan_image(
                item.image_data,
                name=element,
                transformation=transformation,
                local_coordinate_system=f"{item.acquisition.id}_local",
            )
        acquisition_entries.append(entry)
    if footprint_rows:
        store.put_scan_shapes(gpd.GeoDataFrame(footprint_rows, geometry="geometry"))

    channel_specs = [
        {
            "quantity": name,
            "label": str(var.loc[name, "quantity"]),
            "unit": str(var.loc[name, "unit"]),
            "frequency_dependent": bool(var.loc[name, "frequency_dependent"]),
            "frequencies_hz": frequencies if bool(var.loc[name, "frequency_dependent"]) else [],
        }
        for name in channel_names
    ]
    catalog = {
        "schema_version": CATALOG_VERSION,
        "source_folder": str(discovery.root),
        "collections": [
            {
                **collection.to_inspection(),
                "label": collection.label,
                "method": collection.method,
                "acquisition_ids": [item.id for item in collection.acquisitions],
            }
            for collection in collections
        ],
        "acquisitions": acquisition_entries,
        "channel_specs": channel_specs,
        "frequencies_hz": frequencies,
        "warnings": [
            *discovery.warnings,
            *(warning for collection in collections for warning in collection.warnings),
            *(warning for item in prepared for warning in item.catalog_entry.get("warnings", [])),
        ],
    }
    store.manifest["scan_catalog"] = catalog
    store.persist_attrs()
    for stale in sorted(old_elements - {str(item["element"]) for item in acquisition_entries}):
        if stale in store.sdata.images:
            store.delete_element(stale)
    store.ensure_scan_registered_transforms()

    metrics = {
        "n_scan_collections": len(collections),
        "n_scan_acquisitions": len(prepared),
        "n_sites": int(adata.n_obs),
        "n_sites_with_values": int(obs["has_values"].astype(bool).sum()),
        "n_scan_positioned": sum(item.acquisition.positioned for item in prepared),
        "n_scan_processed": sum(item.acquisition.processed for item in prepared),
        "n_scan_reused_elements": reused,
        "channels": channel_names,
        "frequencies_hz": frequencies,
        "collections": [collection.to_inspection() for collection in collections],
    }
    store.add_provenance(
        OpRecord(
            op=OP_NAME,
            op_version=OP_VERSION,
            params=cfg.model_dump(mode="json"),
            inputs={"base_dir": str(cfg.base_dir), "n_acquisitions": len(prepared)},
            outputs={"table": "mech", "shape": "scan_footprints", "images": len(prepared)},
            metrics=metrics,
            content_hash=content_hash,
        )
    )
    return metrics


def _prepare_scan(
    collection: ScanCollection,
    acquisition: ScanAcquisition,
    *,
    include_topography: bool,
) -> _PreparedScan:
    pixels = read_scan_pixels(acquisition)
    count = acquisition.grid_x * acquisition.grid_y
    full = _full_grid(acquisition, pixels.frame)
    coordinates = local_to_stage(
        acquisition,
        full["local_x_um"].to_numpy(dtype=float),
        full["local_y_um"].to_numpy(dtype=float),
    )
    index = full["source_row"].to_numpy(dtype=int)
    static = {
        name: _expand_values(values, index, count)
        for name, values in pixels.static.items()
    }
    dynamic = {
        float(frequency): {
            name: _expand_values(values, index, count)
            for name, values in bucket.items()
        }
        for frequency, bucket in pixels.dynamic.items()
    }
    units = dict(pixels.units)
    warnings = list(acquisition.warnings)

    if acquisition.method == "qi" and include_topography:
        try:
            source = (
                read_qi_image(acquisition.topography_image, source="topography")
                if acquisition.topography_image
                else read_embedded_qi_image(acquisition.raw_path)
            )
            for channel, array in zip(source.channels, source.data):
                quantity = _canonical_image_quantity(str(channel.get("name", "")))
                if not quantity or array.shape != (acquisition.grid_y, acquisition.grid_x):
                    continue
                unit = str(channel.get("unit", ""))
                values = np.asarray(array, dtype="float32").reshape(-1)
                try:
                    canonical_unit, factor = to_canonical_unit(unit)
                except ValueError:
                    canonical_unit, factor = unit, 1.0
                if quantity not in static:
                    static[quantity] = values * float(factor)
                    units[quantity] = canonical_unit
        except Exception as exc:
            warnings.append(f"Topography image could not be read: {exc}")

    maps: list[np.ndarray] = []
    channels: list[dict[str, Any]] = []
    for quantity in sorted(static):
        maps.append(_values_to_grid(static[quantity], acquisition.grid_y, acquisition.grid_x))
        channels.append({
            "key": quantity,
            "quantity": quantity,
            "frequency_hz": None,
            "label": CHANNEL_VOCAB[quantity].quantity if quantity in CHANNEL_VOCAB else _humanize(quantity),
            "unit": units.get(quantity, ""),
            "index": len(maps) - 1,
        })
    for frequency in sorted(dynamic):
        for quantity in sorted(dynamic[frequency]):
            maps.append(_values_to_grid(dynamic[frequency][quantity], acquisition.grid_y, acquisition.grid_x))
            channels.append({
                "key": f"{quantity}@{frequency:g}Hz",
                "quantity": quantity,
                "frequency_hz": float(frequency),
                "label": CHANNEL_VOCAB[quantity].quantity if quantity in CHANNEL_VOCAB else _humanize(quantity),
                "unit": units.get(quantity, ""),
                "index": len(maps) - 1,
            })
    if not maps:
        maps = [np.full((acquisition.grid_y, acquisition.grid_x), np.nan, dtype="float32")]
        channels = [{
            "key": "empty", "quantity": "empty", "frequency_hz": None,
            "label": "No processed values", "unit": "", "index": 0,
        }]

    obs = pd.DataFrame({
        "niche_id": [f"{acquisition.id}:r{row:03d}:c{column:03d}" for row, column in zip(full["row"], full["column"])],
        "label": collection.label,
        "collection_id": collection.id,
        "collection_label": collection.label,
        "acquisition_id": acquisition.id,
        "method": collection.method,
        "source_label": collection.source_label,
        "source_file": str(acquisition.raw_path),
        "source_tsv": str(acquisition.processed_tsv or ""),
        "timestamp": acquisition.timestamp,
        "pixel_row": full["row"].to_numpy(dtype=int),
        "pixel_column": full["column"].to_numpy(dtype=int),
        "curve_index": full["curve_index"].to_numpy(dtype=int),
        "sampling_x_um": float(acquisition.sampling_x_um),
        "sampling_y_um": float(acquisition.sampling_y_um),
        "area_width_um": float(acquisition.sampling_x_um),
        "area_height_um": float(acquisition.sampling_y_um),
        "grid_px_x": acquisition.grid_x,
        "grid_px_y": acquisition.grid_y,
        "scan_angle_rad": float(acquisition.metadata.scan_angle_rad or 0.0),
        "reflected": bool(acquisition.metadata.reflect),
        "positioned": acquisition.positioned,
        "processed": acquisition.processed,
    })
    entry = {
        "id": acquisition.id,
        "collection_id": collection.id,
        "timestamp": acquisition.timestamp,
        "method": collection.method,
        "source_label": collection.source_label,
        "raw_path": str(acquisition.raw_path),
        "processed_tsv": str(acquisition.processed_tsv or ""),
        "processed_image": str(acquisition.processed_image or ""),
        "topography_image": str(acquisition.topography_image or ""),
        "positioned": acquisition.positioned,
        "processed": acquisition.processed,
        "position_um": (
            {"x": float(acquisition.metadata.stage_x_um), "y": float(acquisition.metadata.stage_y_um)}
            if acquisition.positioned else None
        ),
        "size_um": {
            "width": float(acquisition.metadata.scan_w_um or acquisition.sampling_x_um * acquisition.grid_x),
            "height": float(acquisition.metadata.scan_h_um or acquisition.sampling_y_um * acquisition.grid_y),
        },
        "grid": {"x": acquisition.grid_x, "y": acquisition.grid_y},
        "sampling_um": {"x": acquisition.sampling_x_um, "y": acquisition.sampling_y_um},
        "angle_rad": float(acquisition.metadata.scan_angle_rad or 0.0),
        "reflected": bool(acquisition.metadata.reflect),
        "element": acquisition.id,
        "channels": channels,
        "default_quantity": _default_quantity(channels),
        "corners_stage_um": None,
        "warnings": warnings,
    }
    return _PreparedScan(
        collection=collection,
        acquisition=acquisition,
        obs=obs,
        coordinates=coordinates,
        static=static,
        dynamic=dynamic,
        units=units,
        image_data=np.stack(maps).astype("float32"),
        image_channels=channels,
        catalog_entry=entry,
    )


def _full_grid(acquisition: ScanAcquisition, frame: pd.DataFrame) -> pd.DataFrame:
    rows = np.repeat(np.arange(acquisition.grid_y), acquisition.grid_x)
    columns = np.tile(np.arange(acquisition.grid_x), acquisition.grid_y)
    width = float(acquisition.metadata.scan_w_um or acquisition.sampling_x_um * acquisition.grid_x)
    height = float(acquisition.metadata.scan_h_um or acquisition.sampling_y_um * acquisition.grid_y)
    sx = width / max(1, acquisition.grid_x)
    sy = height / max(1, acquisition.grid_y)
    full = pd.DataFrame({
        "row": rows,
        "column": columns,
        "local_x_um": -width / 2 + (columns + 0.5) * sx,
        "local_y_um": height / 2 - (rows + 0.5) * sy,
        "curve_index": np.arange(len(rows), dtype=int),
        "source_row": np.full(len(rows), -1, dtype=int),
    })
    for source_row, record in frame.reset_index(drop=True).iterrows():
        row, column = int(record["row"]), int(record["column"])
        if not (0 <= row < acquisition.grid_y and 0 <= column < acquisition.grid_x):
            continue
        target = row * acquisition.grid_x + column
        full.loc[target, ["local_x_um", "local_y_um", "curve_index", "source_row"]] = [
            float(record["local_x_um"]), float(record["local_y_um"]),
            int(record["curve_index"]), source_row,
        ]
    full[["row", "column", "curve_index", "source_row"]] = full[["row", "column", "curve_index", "source_row"]].astype(int)
    return full


def _expand_values(values: np.ndarray, source_rows: np.ndarray, count: int) -> np.ndarray:
    output = np.full(count, np.nan, dtype="float32")
    valid = (source_rows >= 0) & (source_rows < len(values))
    output[valid] = np.asarray(values, dtype="float32")[source_rows[valid]]
    return output


def _values_to_grid(values: np.ndarray, height: int, width: int) -> np.ndarray:
    if len(values) != height * width:
        raise ValueError(f"scan channel has {len(values)} pixels, expected {height * width}")
    return np.asarray(values, dtype="float32").reshape(height, width)


def _canonical_image_quantity(name: str) -> str:
    aliases = {
        "measured_height": "height",
        "height": "height",
        "adhesion_preview": "adhesion_preview",
        "v_deflection": "v_deflection",
    }
    return aliases.get(name, name if name in CHANNEL_VOCAB else "")


def _default_quantity(channels: list[dict[str, Any]]) -> str:
    available = [str(channel["quantity"]) for channel in channels if channel["quantity"] != "empty"]
    for preferred in ("young_modulus", "storage_modulus", "height", "adhesion"):
        if preferred in available:
            return preferred
    return available[0] if available else ""


def _channel_units(prepared: list[_PreparedScan], names: list[str]) -> dict[str, str]:
    units: dict[str, str] = {}
    for item in prepared:
        for name in names:
            if name in item.units and item.units[name] not in ("", "unknown"):
                units.setdefault(name, item.units[name])
    return units


def _humanize(value: str) -> str:
    return value.replace("_", " ").strip().title()


def _last_run(store: MechStore) -> Optional[dict[str, Any]]:
    runs = store.provenance().get(OP_NAME, [])
    return runs[-1] if runs else None
