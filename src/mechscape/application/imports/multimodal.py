"""Sample-scoped discovery and sequential, resumable modality imports."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Callable

from mechscape.samples import _modality, _skip, bind_sample, mechanomics_folders, source_path
from mechscape.io.project_root import binding_for_source, resolve_store, sample_directory


LABELS = {"mechanomics": "Mechanomics", "spatial_transcriptomics": "Spatial transcriptomics",
          "multiplex_if": "Multiplex IF", "histology": "Histology",
          "spatial_metabolomics": "Spatial metabolomics", "single_cell": "Single-cell reference"}


def _files(folder: Path):
    for current, directories, filenames in os.walk(folder):
        parent = Path(current)
        depth = len(parent.relative_to(folder).parts)
        directories[:] = sorted(name for name in directories
                                if depth < 3 and not name.startswith(".") and not _skip(parent / name))
        for name in sorted(filenames):
            if not name.startswith("."):
                yield parent / name


def discover(source: str | Path, *, sample_manifest: str = "", acquisition_id: str = "") -> dict[str, Any]:
    from mechscape.application.imports.inspection import validate_raw_folder
    source = Path(source).expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"Sample folder does not exist: {source}")
    validate_raw_folder(source)
    binding = bind_sample(sample_manifest, acquisition_id) if sample_manifest else None
    children = mechanomics_folders(source)
    if binding is None and not children:
        binding = binding_for_source(source)
    primary = source
    if children:
        primary = children[0].resolve()
        if binding:
            primary = source_path(Path(binding.dataset_root), next(item.path for item in binding.sample.acquisitions
                                  if item.id == binding.acquisition_id))
        elif len(children) == 1:
            binding = binding_for_source(primary)
    root = sample_directory(primary, binding)
    if children and root == primary and source != primary and binding is None:
        raise ValueError("Choose one biological sample, not a study with separate sample coordinate frames")
    sources: list[tuple[Path, str, str]] = []
    if binding:
        sources = [(source_path(Path(binding.dataset_root), item.path), item.modality, item.relationship)
                   for item in binding.sample.acquisitions]
    # Refresh the actual sample boundary, including sources added after its
    # catalog was saved. Never scan a coarse study's sibling sample folders.
    known_paths = {item[0].resolve() for item in sources}
    inspected_scils_folders = set()
    for item in sorted(root.iterdir()):
        if item.name.startswith(".") or _skip(item) or item.resolve() in known_paths:
            continue
        kind = _modality(item.name)
        if item.is_dir() and item.name.casefold().replace(" ", "_").startswith("single_cell"):
            kind = "single_cell"
        if item.is_dir() and kind:
            sources.append((item, kind, "unknown"))
        elif not kind:
            for file in _files(item) if item.is_dir() else [item]:
                if file.name == "filtered_feature_bc_matrix.h5":
                    sources.append((file.parent, "spatial_transcriptomics", "unknown"))
                elif file.name.lower().endswith((".svs", ".ome.tif", ".ome.tiff")):
                    sources.append((file, "histology" if file.suffix.lower() == ".svs" else "multiplex_if", "unknown"))
                elif file.suffix.lower() == ".csv":
                    from mechscape.io.scils import coordinate_exports
                    if file.parent not in inspected_scils_folders:
                        inspected_scils_folders.add(file.parent)
                        sources.extend((candidate, "spatial_metabolomics", "unknown") for candidate in coordinate_exports(file.parent))
    if not any(kind == "mechanomics" for _, kind, _ in sources):
        sources.insert(0, (primary, "mechanomics", "unknown"))
    acquisitions = []
    modalities = []
    seen = set()
    for path, kind, relationship in sources:
        if kind == "mechanomics":
            acquisitions.append({"path": str(path), "name": path.name})
            continue
        files = list(_files(path)) if path.is_dir() else [path]
        if kind == "spatial_transcriptomics":
            candidates = sorted({item.parent for item in files if item.name == "filtered_feature_bc_matrix.h5"}) or [path]
        elif kind in {"multiplex_if", "histology"}:
            candidates = [item for item in files if item.name.lower().endswith((".svs", ".ome.tif", ".ome.tiff"))] or [path]
        elif kind == "spatial_metabolomics" and path.is_dir():
            from mechscape.io.scils import coordinate_exports
            candidates = sorted({candidate for folder in {path, *(item.parent for item in files)}
                                 for candidate in coordinate_exports(folder)}) or [path]
        else:
            candidates = [path]
        for candidate in candidates:
            identity = hashlib.sha256(f"{kind}:{candidate.resolve()}".encode()).hexdigest()[:16]
            if identity in seen:
                continue
            seen.add(identity)
            item = {"id": identity, "name": candidate.name, "modality": kind, "label": LABELS[kind],
                    "path": str(candidate), "relationship": relationship, "supported": False,
                    "reason": "No compatible importer is available for this source", "summary": ""}
            try:
                if kind == "spatial_transcriptomics":
                    from mechscape.io.spatial_transcriptomics import inspect_source
                    inspection = inspect_source(candidate)
                    item.update(supported=True, reason="", summary=f"{inspection['positioned_spots']} positioned spots; {inspection['n_genes']} genes; source pixels")
                elif kind in {"multiplex_if", "histology"} and candidate.is_file():
                    from mechscape.io.microscopy import inspect_source
                    inspection = inspect_source(candidate)
                    item.update(supported=True, reason="", summary=f"{len(inspection['channels'])} channels; linked image")
                elif kind == "spatial_metabolomics":
                    from mechscape.io.scils import inspect_source
                    inspection = inspect_source(candidate)
                    item.update(supported=True, reason="", summary=f"{inspection['n_spots']} positioned spots; SCiLS {inspection['normalization']}; {inspection['coordinate_unit']}")
                elif kind == "single_cell":
                    item["reason"] = "Reference data; no spatial coordinates for registration"
            except (ValueError, OSError, KeyError, TypeError) as exc:
                item["reason"] = str(exc)
            modalities.append(item)
    existing = resolve_store(root)
    from mechscape.io.store import is_zarr_store
    return {"sample_folder": str(root), "sample_name": binding.sample.name if binding else root.name,
            "sample_manifest": sample_manifest, "acquisition_id": acquisition_id,
            "mechanomics_sources": acquisitions, "primary_source": str(primary), "modalities": modalities,
            "existing_project": str(existing) if is_zarr_store(existing) else None}


def selected_sources(discovery: dict, identifiers: list[str]) -> list[dict]:
    catalog = {item["id"]: item for item in discovery["modalities"]}
    if set(identifiers) - catalog.keys():
        raise ValueError("Detected omics sources changed. Inspect the sample folder again.")
    selected = [catalog[key] for key in dict.fromkeys(identifiers)]
    for item in selected:
        if not item["supported"]:
            raise ValueError(f"{item['name']}: {item['reason']}")
    return selected


def import_modality(store, source: dict, *, cancelled: Callable[[], bool] = lambda: False) -> dict:
    from mechscape.io.workspace import load_workspace, save_workspace
    from mechscape.models.project import ModalityLayer, PluginDependency
    from mechscape.models.provenance import OpRecord
    document = load_workspace(store.path)
    path = Path(source["path"]).resolve()
    reference = path / "filtered_feature_bc_matrix.h5" if source["modality"] == "spatial_transcriptomics" and path.is_dir() else path
    inputs = [reference, reference.parent / "Spatial-Projection.csv"] if source["modality"] == "spatial_transcriptomics" else [reference]
    if source["modality"] == "spatial_metabolomics":
        from mechscape.io.scils import source_files
        coordinate_file, spectra_file, companion = source_files(path)
        reference = coordinate_file
        inputs = [coordinate_file, spectra_file] + ([companion] if companion else [])
    signature = {str(item): [item.stat().st_size, item.stat().st_mtime_ns] for item in inputs}
    existing = next((item for item in document.modality_layers
                     if Path(item.source_reference).resolve() == reference and (item.modality == source["modality"]
                     or item.modality in {"histology", "multiplex_if"} and source["modality"] in {"histology", "multiplex_if"})), None)
    if existing:
        if existing.metadata.get("import_signature", signature) != signature:
            raise ValueError(f"{source['name']}: source files changed since import; existing data has not been overwritten")
        return {"layer_id": existing.id, "skipped": True}
    if cancelled():
        raise RuntimeError("Import cancelled")
    registration_pending = True
    if source["modality"] in {"spatial_transcriptomics", "spatial_metabolomics"}:
        if source["modality"] == "spatial_metabolomics":
            from mechscape.io.scils import import_source
        else:
            from mechscape.io.spatial_transcriptomics import import_source
        layer = import_source(store, path, cancelled=cancelled)
        document = load_workspace(store.path)
        layer = next(item for item in document.modality_layers if item.id == layer.id)
    else:
        from mechscape.io.microscopy import add_linked_layer, catalog_json
        image = next((item for item in catalog_json(store)["layers"]
                      if Path(item["resolved_source_path"]).resolve() == reference), None)
        if image and image.get("source_changed"):
            raise ValueError(f"{source['name']}: microscopy source changed; relink or review the existing image first")
        if image is None:
            image = add_linked_layer(store, {"path": str(path), "name": source["name"], "storage_mode": "linked"})
        registration_pending = not image["registered"]
        layer = ModalityLayer(id=image["id"], modality=source["modality"], name=source["name"],
            coordinate_system=f"microscopy_{image['id']}_px", unit="source pixels",
            calibrated=bool(image.get("pixel_size_x_um") and image.get("pixel_size_y_um")),
            source_reference=str(path), plugin_id="org.mechscape.multiplexif", plugin_version="1.0.0",
            metadata={"channels": image["channels"], "width": image["width"], "height": image["height"]})
        if image["registered"]:
            layer.transform_ids.append(f"{layer.id}:{image['registration_revision']}")
        document.modality_layers.append(layer)
        if not any(item.id == layer.plugin_id for item in document.plugin_dependencies):
            document.plugin_dependencies.append(PluginDependency(id=layer.plugin_id, version="1.0.0", sha256=""))
    layer.metadata.update(import_source_id=source["id"], relationship=source["relationship"], registration_pending=registration_pending, import_signature=signature)
    save_workspace(store.path, document)
    store.add_provenance(OpRecord(op="modality_import", op_version="1.0.0",
        params={"modality": layer.modality, "relationship": source["relationship"]},
        inputs={"source": str(path)}, outputs={"layer_id": layer.id}, metrics={"registered": not registration_pending},
        content_hash=hashlib.sha256(f"{source['id']}:{signature}".encode()).hexdigest()), mirror_table=False)
    return {"layer_id": layer.id, "modality": layer.modality, "skipped": False}
