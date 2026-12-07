"""Sample-root project discovery and non-destructive adoption of legacy stores."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ConfigDict

from mechscape.models.samples import SampleBinding
from mechscape.samples import _atomic_yaml, _read_yaml, load_sample, source_path


class SampleProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    sample_uid: str
    acquisition_id: str
    sample_manifest: Literal["sample.yaml"] = "sample.yaml"


def binding_for_source(source: str | Path) -> SampleBinding | None:
    """Reuse catalog identity for an exact acquisition path, never a name match."""
    from mechscape.samples import bind_sample, catalog, discover_samples, find_sample_root
    source = Path(source).expanduser().resolve()
    root = find_sample_root(source)
    if root is None or not source.is_relative_to(root):
        return None
    if (root / "catalog/library.yaml").is_file():
        matches = [(row, acquisition) for row in catalog(root)["samples"] for acquisition in row["acquisitions"]
                   if acquisition["modality"] == "mechanomics" and Path(acquisition["source_path"]) == source]
        if len(matches) == 1:
            row, acquisition = matches[0]
            if row["manifest_path"]:
                return bind_sample(row["manifest_path"], acquisition["id"], source)
    matches = [(sample, acquisition) for sample in discover_samples(root) for acquisition in sample.acquisitions
               if acquisition.modality == "mechanomics" and source_path(root, acquisition.path) == source]
    if len(matches) == 1:
        sample, acquisition = matches[0]
        return SampleBinding(manifest_path="", dataset_root=str(root), acquisition_id=acquisition.id, sample=sample)
    return None


def sample_directory(source: str | Path, binding: SampleBinding | None = None) -> Path:
    """Do not mistake a coarse study's AFM siblings for one biological sample."""
    source = Path(source).expanduser().resolve()
    if not source.name.lower().startswith("spatial_mechanomics"):
        return source
    from mechscape.samples import mechanomics_folders
    siblings = {p.resolve() for p in mechanomics_folders(source.parent)}
    known = {source_path(Path(binding.dataset_root), item.path) for item in binding.sample.acquisitions
             if item.modality == "mechanomics"} if binding else {source}
    # Paper datasets associate a sibling ST folder by sample-name match. Those
    # acquisitions do not establish a sample directory at their shared parent.
    if binding and any(item.association_basis == "sample_name_match" for item in binding.sample.acquisitions):
        return source
    return source.parent if siblings <= known else source


def root_document(path: str | Path) -> tuple[Path, dict] | None:
    path = Path(path).expanduser().resolve()
    manifest = path / "project.yaml" if path.is_dir() else path
    if not manifest.is_file():
        return None
    raw = _read_yaml(manifest)
    if not isinstance(raw, dict) or "sample_project" not in raw:
        return None
    SampleProject.model_validate(raw["sample_project"])
    config = raw.get("mechscape_project")
    if not isinstance(config, dict) or not isinstance(config.get("store_path"), str):
        raise ValueError("Sample project requires a store_path")
    reference = config["store_path"]
    # Validate the portable manifest syntax independently of the current host.
    relative = PurePosixPath(reference)
    if relative.is_absolute() or PureWindowsPath(reference).drive or "\\" in reference or ".." in relative.parts:
        raise ValueError("Sample project store must be inside the sample root")
    target = (manifest.parent / relative).resolve()
    if not target.is_relative_to(manifest.parent):
        raise ValueError("Sample project store cannot escape through a symlink")
    return manifest.parent, raw


def resolve_store(path: str | Path) -> Path:
    candidate = Path(path).expanduser().resolve()
    document = root_document(candidate)
    if document:
        root, raw = document
        return (root / raw["mechscape_project"]["store_path"]).resolve()
    if candidate.is_dir() and not candidate.name.endswith(".zarr"):
        preferred = candidate / "data.mscape.zarr"
        stores = sorted(p for p in candidate.glob("*.mscape.zarr") if p.is_dir() and not p.name.startswith("._"))
        if preferred.exists():
            return preferred
        if len(stores) == 1:
            return stores[0]
        if len(stores) > 1:
            raise ValueError("Several projects exist here; choose a project.yaml or an individual store")
    return candidate


def project_root_for_store(store_path: str | Path) -> Path | None:
    store = Path(store_path).expanduser().resolve()
    if store.name.startswith("."):
        return None  # Interrupted import workspaces must remain isolated.
    for parent in store.parents:
        manifest = parent / "project.yaml"
        if manifest.is_file():
            document = root_document(manifest)
            if document and resolve_store(manifest) == store:
                return parent
    return None


def import_destination(source: Path, binding: SampleBinding | None = None) -> Path:
    root = sample_directory(source, binding)
    if (root / "project.yaml").exists():
        raise ValueError("This sample already has a project.yaml. Open its project to add modalities; use a separate sample folder for another project.")
    return root / "data.mscape.zarr"


def publish_project(store, root: str | Path, binding: SampleBinding | None = None) -> Path:
    """Commit project.yaml last; never relocate stores or overwrite other projects."""
    from mechscape.io.workspace import load_workspace
    from mechscape.models.config import MechPipelineConfig
    from mechscape.samples import AcquisitionSource, SampleManifest, _identity

    root = Path(root).expanduser().resolve()
    store_path = store.path.resolve()
    if not store_path.is_relative_to(root):
        raise ValueError("The store must be inside the sample folder")
    manifest = root / "project.yaml"
    if manifest.exists():
        document = root_document(manifest)
        if not document or resolve_store(manifest) != store_path:
            raise ValueError("The sample root already contains a different project")
        marker = SampleProject.model_validate(document[1]["sample_project"])
        if binding and marker.sample_uid != binding.sample.id:
            raise ValueError("The sample root belongs to a different sample")
        return root
    workspace = load_workspace(store_path)
    binding = binding or workspace.sample_binding
    if (root / "workspace.json").exists() and (root / "workspace.json").read_text(encoding="utf-8") != workspace.model_dump_json(indent=2):
        raise ValueError("The sample root already contains a different workspace")
    if binding:
        sample, dataset_root = binding.sample, Path(binding.dataset_root)
        acquisition_id = binding.acquisition_id
    else:
        source = Path(store.manifest.get("_import_source") or store_path.parent).resolve()
        if not source.is_relative_to(root):
            raise ValueError("The AFM source must be inside the sample folder")
        dataset_root = root
        acquisition_id = _identity(source.relative_to(root).as_posix())
        sample = SampleManifest(id=_identity(root.as_posix()), name=store.sample_id, study_id="", study_name="",
            acquisitions=[AcquisitionSource(id=acquisition_id, name=source.name, modality="mechanomics", path=source.relative_to(root).as_posix())])
        for layer in workspace.modality_layers:
            if layer.modality not in {"spatial_transcriptomics", "spatial_metabolomics", "histology", "multiplex_if"}:
                continue
            reference = Path(layer.source_reference).resolve()
            if layer.modality == "spatial_transcriptomics":
                reference = reference.parent
            if reference.is_relative_to(root):
                relative = reference.relative_to(root).as_posix()
                sample.acquisitions.append(AcquisitionSource(id=_identity(relative), name=layer.name,
                    modality=layer.modality, path=relative))
    sample_path = root / "sample.yaml"
    if sample_path.exists():
        old_root, old_sample = load_sample(sample_path)
        if old_root != dataset_root or old_sample.id != sample.id:
            raise ValueError("Existing sample.yaml has a conflicting identity")
        sample = old_sample
    config = MechPipelineConfig.model_validate(store.manifest.get("_pipeline_config") or {
        "sample_id": store.sample_id, "store_path": str(store_path)})
    raw = config.model_dump(mode="json", exclude_none=True, by_alias=True)
    raw.update(schema_version="0.2", store_path=store_path.relative_to(root).as_posix())
    for stage, key in (("tilt_merge", "tiling_folder"), ("import_scans", "base_dir"), ("import_scans", "processed_dir"),
                       ("build_layer", "base_dir"), ("build_layer", "qi_folder"), ("import_qi", "qi_folder")):
        if raw.get(stage) and raw[stage].get(key):
            raw[stage][key] = Path(os.path.relpath(Path(raw[stage][key]).resolve(), root)).as_posix()
    payload = {"dataset_root": Path(os.path.relpath(dataset_root, root)).as_posix(), "sample": sample.model_dump(mode="json")}
    _atomic_yaml(sample_path, payload)
    workspace.sample_binding = SampleBinding(manifest_path=str(sample_path), dataset_root=str(dataset_root), acquisition_id=acquisition_id, sample=sample)
    # Write using the normal atomic workspace writer before publishing the root.
    # Its legacy sidecar remains available as recovery data after adoption.
    from mechscape.io.workspace import write_workspace
    write_workspace(root / "workspace.json", workspace)
    (root / "results").mkdir(exist_ok=True)
    _atomic_yaml(manifest, {"sample_project": SampleProject(sample_uid=sample.id, acquisition_id=acquisition_id).model_dump(), "mechscape_project": raw})
    return root
