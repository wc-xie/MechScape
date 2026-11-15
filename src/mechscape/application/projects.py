"""Shared project summaries; no HTTP or renderer dependencies."""

from typing import Any
from mechscape.models.project import ProjectSummary
from mechscape.io.workspace import load_workspace
from .processing.features import parameter_table, feature_catalog


def summarize(store, *, read_only=True) -> ProjectSummary:
    import numpy as np
    from mechscape.io.microscopy import catalog_json
    from mechscape.io.project_root import project_root_for_store

    sd = store.sdata
    document = load_workspace(store.path)
    channel_meta: dict[str, dict[str, Any]] = {}
    n_sites_with_values = 0
    if "mech" in sd.tables:
        table = parameter_table(store)
        if "has_values" in table.obs:
            n_sites_with_values = int(table.obs["has_values"].astype(bool).sum())
        elif table.n_vars:
            n_sites_with_values = int(
                np.isfinite(np.asarray(table.X, dtype=float)).any(axis=1).sum()
            )
        for channel in map(str, table.var_names):
            meta: dict[str, Any] = {}
            for column in ("quantity", "unit", "source", "description"):
                if column in table.var.columns:
                    value = table.var.loc[channel, column]
                    if value is not None and str(value) not in ("", "nan"):
                        meta[column] = str(value)
            channel_meta[channel] = meta
    microscopy = catalog_json(store)
    interpolation_layers = list(store.manifest.get("interpolation_catalog", {}).get("layers", []))
    scan_catalog = feature_catalog(store, store.manifest.get("scan_catalog", {}))
    scan_collections = list(scan_catalog.get("collections", []))
    scan_acquisitions = list(scan_catalog.get("acquisitions", []))
    mechanical_channels = list(table.var_names) if "mech" in sd.tables else []
    microscopy_feature_channels = [
        str(channel)
        for (name, table) in sd.tables.items()
        if str(name).startswith("microscopy_features_")
        for channel in table.var_names
    ]
    return ProjectSummary.model_validate(
        {
            "path": str(store.path),
            "project_root": str(project_root_for_store(store.path) or ""),
            "sample_id": store.sample_id,
            "sample_binding": document.sample_binding.model_dump(mode="json")
            if document.sample_binding
            else None,
            "read_only": read_only,
            "images": list(sd.images),
            "tables": list(sd.tables),
            "shapes": list(sd.shapes),
            "n_sites": int(sd.tables["mech"].n_obs) if "mech" in sd.tables else 0,
            "n_sites_with_values": n_sites_with_values,
            "channels": mechanical_channels + microscopy_feature_channels,
            "mechanical_channels": mechanical_channels,
            "parameter_set": table.uns.get("mechanical_feature_set")
            if "mech" in sd.tables
            else None,
            "microscopy_feature_channels": microscopy_feature_channels,
            "channel_meta": channel_meta,
            "channel_specs": scan_catalog.get("channel_specs", []),
            "frequencies_hz": scan_catalog.get("frequencies_hz", []),
            "scan_collections": scan_collections,
            "n_scan_collections": len(scan_collections),
            "n_scan_acquisitions": len(scan_acquisitions),
            "microscopy_layers": microscopy["layers"],
            "n_microscopy_layers": len(microscopy["layers"]),
            "interpolation_layers": interpolation_layers,
            "n_interpolation_layers": len(interpolation_layers),
            "n_qi_rois": len(store.manifest.get("qi_catalog", {}).get("rois", [])),
            "n_qi_positioned": sum(
                (
                    bool(roi.get("positioned"))
                    for roi in store.manifest.get("qi_catalog", {}).get("rois", [])
                )
            ),
            "qi_channels": list(store.manifest.get("qi_catalog", {}).get("channel_meta", {})),
            "group_count": len(document.groups),
            "fit_count": len(document.fits),
            "analysis_count": len(document.analyses),
            "cohort_count": len(document.cohorts),
            "stages": {
                op: {"runs": len(runs), "latest": runs[-1].get("metrics", {})}
                for (op, runs) in store.provenance().items()
            },
            "registered": "registration" in store.manifest,
            "registration": store.manifest.get("registration"),
            "last_run": store.manifest.get("last_run"),
        }
    )
