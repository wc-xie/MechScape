"""Optional pipeline stage for high-resolution QI ROI images."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

import geopandas as gpd
from shapely.geometry import Polygon
from spatialdata.transformations import Identity

from mechscape.core.hashing import combined_hash, hash_config
from mechscape.core.provenance import OpRecord
from mechscape.io.qi import (
    QiDiscovery,
    image_corners,
    lightweight_qi_fingerprint,
    discover_qi_rois,
    qi_pixel_to_stage,
    read_embedded_qi_image,
    read_qi_image,
)
from mechscape.io.store import MechStore
from mechscape.preprocess.config import ImportQiConfig


OP_NAME = "import_qi"
OP_VERSION = "0.2.0"
ProgressCallback = Callable[[int, int, str], None]


def import_qi(
    store: MechStore,
    cfg: ImportQiConfig,
    *,
    force: bool = False,
    qc: bool = True,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Import compact QI image channels and spatial ROI footprints."""
    del qc  # The catalog and rendered endpoints are the QI visual QC for v1.
    discovery = discover_qi_rois(cfg.qi_folder)
    content_hash = combined_hash(
        OP_VERSION,
        hash_config(cfg),
        lightweight_qi_fingerprint(discovery),
    )
    prior = _last_run(store)
    prior_catalog = store.manifest.get("qi_catalog", {})
    prior_rois = {
        roi.get("id"): roi
        for roi in prior_catalog.get("rois", [])
        if isinstance(roi, dict) and roi.get("id")
    }
    project_frame = _project_qi_frame(store)
    prior_elements = {
        source.get("element")
        for roi in prior_catalog.get("rois", [])
        for source in roi.get("sources", {}).values()
        if isinstance(source, dict) and source.get("element")
    }
    if prior and prior.get("content_hash") == content_hash and not force:
        catalog = store.manifest.get("qi_catalog", {})
        elements = {
            source.get("element")
            for roi in catalog.get("rois", [])
            for source in roi.get("sources", {}).values()
            if isinstance(source, dict)
        }
        if elements and all(name in store.sdata.images for name in elements):
            return {**prior.get("metrics", {}), "skipped": True}

    catalog_rois: list[dict[str, Any]] = []
    channel_meta: dict[str, dict[str, str]] = {}
    warnings = list(discovery.warnings)
    polygons: list[Polygon] = []
    shape_rows: list[dict[str, Any]] = []
    reused_elements = 0
    total = len(discovery.rois)

    for index, roi in enumerate(discovery.rois, start=1):
        if progress:
            progress(index, total, roi.id)
        center_um, placement_frame = _placement_center(roi.metadata, project_frame)
        positioned = bool(center_um and roi.metadata and roi.metadata.scan_w_um and roi.metadata.scan_h_um)
        entry: dict[str, Any] = {
            "id": roi.id,
            "timestamp": roi.timestamp,
            "label": roi.label,
            "source_label": roi.source_label,
            "positioned": positioned,
            "processed": roi.processed,
            "position_um": None,
            "size_um": None,
            "corners_stage_um": None,
            "channels": [],
            "default_channel": "",
            "sources": {},
            "warnings": list(roi.warnings),
            "raw_path": str(roi.raw_path) if roi.raw_path else "",
        }
        if center_um and roi.metadata:
            entry["position_um"] = {
                "x": float(center_um[0]),
                "y": float(center_um[1]),
            }
            entry["size_um"] = {
                "width": float(roi.metadata.scan_w_um or 0.0),
                "height": float(roi.metadata.scan_h_um or 0.0),
            }
        if project_frame == "legacy-instrument" and placement_frame != project_frame:
            entry["warnings"].append(
                "Legacy project position was unavailable; used the sample-surface QI position."
            )

        loaded_sources: list[tuple[str, Any, str]] = []
        if cfg.include_topography:
            try:
                if roi.topography_path:
                    loaded_sources.append(
                        ("topography", read_qi_image(roi.topography_path, source="topography"), str(roi.topography_path))
                    )
                elif roi.raw_path:
                    loaded_sources.append(
                        ("topography", read_embedded_qi_image(roi.raw_path), f"{roi.raw_path}::data-image.jpk-qi-image")
                    )
            except Exception as exc:  # one incomplete QI must not abort the experiment import
                entry["warnings"].append(f"Topography image could not be read: {exc}")
        if cfg.include_processed and roi.processed_path:
            try:
                loaded_sources.append(
                    ("processed", read_qi_image(roi.processed_path, source="processed"), str(roi.processed_path))
                )
            except Exception as exc:
                entry["warnings"].append(f"Processed image could not be read: {exc}")

        for source_kind, image, source_path in loaded_sources:
            height, width = image.data.shape[-2:]
            transform = None
            if positioned and roi.metadata and center_um:
                transform = qi_pixel_to_stage(roi.metadata, width, height, center_um=center_um)
                if entry["corners_stage_um"] is None:
                    entry["corners_stage_um"] = image_corners(transform, width, height)
            element = f"{roi.id}_{source_kind}"
            # A stage interrupted after an element write can resume without
            # replacing all completed images.  Force remains the explicit way
            # to rebuild them after source data changes.
            if element in store.sdata.images and not force:
                reused_elements += 1
                previous = prior_rois.get(roi.id, {})
                if transform is not None and previous.get("corners_stage_um") != entry["corners_stage_um"]:
                    store.update_qi_image_transform(element, transform)
            else:
                store.put_qi_image(
                    image.data,
                    name=element,
                    transformation=transform,
                    local_coordinate_system=None if transform else f"{roi.id}_local",
                )
            names = [str(channel["name"]) for channel in image.channels]
            entry["sources"][source_kind] = {
                "element": element,
                "path": source_path,
                "width": width,
                "height": height,
                "channels": names,
                "channel_indices": {name: offset for offset, name in enumerate(names)},
            }
            for channel in image.channels:
                name = str(channel["name"])
                if name not in entry["channels"]:
                    entry["channels"].append(name)
                channel_meta.setdefault(name, dict(channel))

        entry["default_channel"] = _default_channel(entry["channels"])
        if not entry["sources"]:
            entry["warnings"].append("No displayable QI image source was available.")
        if entry["positioned"] and entry["corners_stage_um"]:
            polygon = Polygon(entry["corners_stage_um"])
            polygons.append(polygon)
            shape_rows.append(
                {
                    "geometry": polygon,
                    "roi_id": roi.id,
                    "label": roi.label,
                    "source_label": roi.source_label,
                }
            )
        catalog_rois.append(entry)

    footprints_changed = _footprint_signature(prior_catalog.get("rois", [])) != _footprint_signature(catalog_rois)
    if shape_rows:
        if "qi_rois" not in store.sdata.shapes or force or footprints_changed:
            store.put_qi_shapes(gpd.GeoDataFrame(shape_rows, geometry="geometry"))
    elif "qi_rois" in store.sdata.shapes:
        store.delete_element("qi_rois")

    catalog = {
        "schema_version": "1.0",
        "source_folder": str(discovery.folder),
        "placement_frame": project_frame,
        "default_channel": _default_channel(list(channel_meta)),
        "channel_meta": channel_meta,
        "rois": catalog_rois,
        "warnings": warnings,
    }
    store.manifest["qi_catalog"] = catalog
    # Only root attrs changed.  Avoid SpatialData.write_metadata(), which scans
    # and stats every image group and is especially slow on network volumes.
    store.persist_attrs()
    current_elements = {
        source.get("element")
        for roi in catalog_rois
        for source in roi.get("sources", {}).values()
        if isinstance(source, dict) and source.get("element")
    }
    for stale_element in sorted(prior_elements - current_elements):
        if stale_element in store.sdata.images:
            store.delete_element(str(stale_element))
    store.ensure_qi_registered_transforms()

    metrics = {
        **discovery.counts(),
        "n_qi_positioned": sum(bool(roi["positioned"]) for roi in catalog_rois),
        "n_qi_unplaced": sum(not bool(roi["positioned"]) for roi in catalog_rois),
        "n_qi_with_images": sum(bool(roi["sources"]) for roi in catalog_rois),
        "n_qi_reused_elements": reused_elements,
        "qi_channels": list(channel_meta),
        "qi_folder": str(discovery.folder),
        "warnings": warnings + [warning for roi in catalog_rois for warning in roi["warnings"]],
    }
    # QI is intentionally independent from the mechanomics table.  Keep the
    # provenance in the project manifest so adding QI does not rewrite that
    # table (which is expensive over SMB and needlessly changes niche data).
    store.add_provenance(
        OpRecord(
            op=OP_NAME,
            op_version=OP_VERSION,
            params=cfg.model_dump(mode="json"),
            inputs={"qi_folder": str(discovery.folder), "n_qi_rois": len(discovery.rois)},
            outputs={"shape": "qi_rois", "images": sum(len(roi["sources"]) for roi in catalog_rois)},
            metrics=metrics,
            content_hash=content_hash,
        ),
        mirror_table=False,
    )
    return metrics


def _default_channel(channels: list[str]) -> str:
    for preferred in ("young_modulus", "measured_height", "height"):
        if preferred in channels:
            return preferred
    return channels[0] if channels else ""


def _last_run(store: MechStore) -> Optional[dict[str, Any]]:
    runs = store.provenance().get(OP_NAME, [])
    return runs[-1] if runs else None


def _project_qi_frame(store: MechStore) -> str:
    """Choose the coordinate convention already used by the project."""
    frame = str(store.manifest.get("stage_um", {}).get("coordinate_frame", ""))
    return "legacy-instrument" if frame.startswith("legacy") else "sample-surface"


def _placement_center(metadata, project_frame: str) -> tuple[Optional[tuple[float, float]], str]:
    if metadata is None:
        return None, project_frame
    if (
        project_frame == "legacy-instrument"
        and metadata.legacy_stage_x_um is not None
        and metadata.legacy_stage_y_um is not None
    ):
        return (
            (float(metadata.legacy_stage_x_um), float(metadata.legacy_stage_y_um)),
            "legacy-instrument",
        )
    if metadata.has_position:
        return ((float(metadata.stage_x_um), float(metadata.stage_y_um)), "sample-surface")
    return None, project_frame


def _footprint_signature(rois: list[dict[str, Any]]) -> list[tuple[str, Any]]:
    return [
        (str(roi.get("id", "")), roi.get("corners_stage_um"))
        for roi in rois
        if isinstance(roi, dict) and roi.get("positioned")
    ]
