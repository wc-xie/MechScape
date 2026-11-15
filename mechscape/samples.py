"""Sample identities and a portable catalog over existing research folders.

Discovery reads directory entries, not scientific arrays. Folder-name matches
are source associations only; they never establish same-section registration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path, PureWindowsPath
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Modality = Literal["mechanomics", "histology", "multiplex_if", "spatial_transcriptomics", "spatial_metabolomics", "single_cell"]
Relationship = Literal["unknown", "same_section", "serial_section", "same_specimen", "reference"]
SKIP = {"archive", "cache", "explore", "regionresults", "saiviewersetting", "aggr", "catalog", "results", "processed"}
IMAGE_SUFFIXES = (".svs", ".ome.tif", ".ome.tiff", ".tif", ".tiff", ".png", ".jpg", ".jpeg")


class AcquisitionSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str
    modality: Modality
    path: str
    projects: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    relationship: Relationship = "unknown"
    association_basis: str = "sample_folder"
    section_id: str = ""
    pixel_size_um: float | None = Field(None, gt=0, allow_inf_nan=False)

    @field_validator("path")
    @classmethod
    def relative_path(cls, value: str) -> str:
        if not value or "\\" in value or Path(value).is_absolute() or PureWindowsPath(value).drive or ".." in Path(value).parts:
            raise ValueError("Source paths must be relative to the dataset root and cannot escape it")
        return value

    @field_validator("projects", "images")
    @classmethod
    def relative_paths(cls, values: list[str]) -> list[str]:
        return [cls.relative_path(value) for value in values]


class SampleManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str = Field(min_length=1, max_length=200)
    study_id: str
    study_name: str
    tissue: str = ""
    group: str = ""
    specimen_id: str = ""
    section_id: str = ""
    condition: str = ""
    notes: str = ""
    acquisitions: list[AcquisitionSource] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Sample name cannot be empty")
        return value.strip()

    @model_validator(mode="after")
    def unique_acquisitions(self):
        if len({source.id for source in self.acquisitions}) != len(self.acquisitions):
            raise ValueError("Acquisition IDs must be unique within a sample")
        return self


class StudyManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str
    samples: list[str] = Field(max_length=5000)
    reference_sources: list[AcquisitionSource] = Field(default_factory=list)


class LibraryManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    samples: list[str] = Field(max_length=5000)
    studies: list[str] = Field(default_factory=list, max_length=500)


class SampleBinding(BaseModel):
    """Project-pinned identity; remains readable when the catalog is offline."""
    model_config = ConfigDict(extra="forbid")
    manifest_path: str
    dataset_root: str
    acquisition_id: str
    sample: SampleManifest


def _identity(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _children(path: Path) -> list[Path]:
    return sorted((item for item in path.iterdir() if not item.name.startswith(".")), key=lambda item: item.name.casefold())


def _skip(path: Path) -> bool:
    name = path.name.casefold()
    return (name in SKIP or "deprecated" in name or name.startswith("processed") or "_processed" in name
            or name.endswith((".zarr", ".mscape.qc", ".mscape-project")) or path.is_symlink())


def mechanomics_folders(folder: Path) -> list[Path]:
    return [path for path in _children(folder) if path.is_dir() and not _skip(path)
            and path.name.casefold().startswith("spatial_mechanomics")]


def _walk(path: Path, depth: int):
    for current, directories, files in os.walk(path, followlinks=False):
        folder = Path(current)
        level = len(folder.relative_to(path).parts)
        directories[:] = sorted(name for name in directories if not name.startswith(".") and not _skip(folder / name)) if level < depth else []
        yield folder, [name for name in files if not name.startswith(".")]


def find_sample_root(start: str | Path | None = None) -> Path | None:
    configured = os.environ.get("MECHSCAPE_DATA_ROOT")
    candidates = [Path(configured).expanduser()] if configured else []
    package_root = Path(__file__).resolve().parents[1]
    try:
        working_root = Path(start) if start is not None else Path.cwd()
    except OSError:
        working_root = package_root
    for seed in (working_root, package_root):
        for parent in (seed, *seed.parents):
            candidates.extend((parent, parent / "omics_data"))
    for candidate in candidates:
        if (candidate / "By-Tissue").is_dir() or (candidate / "By-Project").is_dir() or (candidate / "catalog/library.yaml").is_file():
            return candidate.resolve()
    return None


def source_path(root: Path, value: str) -> Path:
    AcquisitionSource.relative_path(value)
    candidate = (root / value).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise ValueError("Source symlink escapes the dataset root")
    return candidate


def _source(root: Path, path: Path, modality: Modality, *, basis="sample_folder") -> AcquisitionSource:
    relative = path.relative_to(root).as_posix()
    projects: list[str] = []
    images: list[str] = []
    if path.is_dir():
        # Existing Zarr stores are listed, never opened or traversed.
        projects = [item.relative_to(root).as_posix() for item in _children(path)
                    if item.is_dir() and item.name.endswith(".mscape.zarr")]
        if modality in {"histology", "multiplex_if"}:
            images = [(folder / name).relative_to(root).as_posix() for folder, files in _walk(path, 2)
                      for name in files if name.lower().endswith(IMAGE_SUFFIXES)]
    return AcquisitionSource(id=_identity(relative), name=path.name, modality=modality, path=relative,
                             projects=projects, images=sorted(images), association_basis=basis)


def _modality(name: str) -> Modality | None:
    name = name.casefold().replace("-", "_").replace(" ", "_")
    if name.startswith(("spatial_mechanomics", "mechanomics")):
        return "mechanomics"
    if name in {"masson", "sirius_red", "histology", "he", "h&e"}:
        return "histology"
    if name in {"fluorescence", "multiplex_if", "immunofluorescence"}:
        return "multiplex_if"
    if name.startswith(("spatial_transcriptomics", "spatial_transcriptonics")):
        return "spatial_transcriptomics"
    if name.startswith("spatial_metabolomics"):
        return "spatial_metabolomics"
    return None


def _normal(value: str) -> str:
    # Only separators/case are normalized. Token reordering would invent pairs.
    return re.sub(r"[-_\s]+", "-", value).casefold()


def discover_samples(root: str | Path) -> list[SampleManifest]:
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Dataset folder does not exist: {root}")
    samples: list[SampleManifest] = []
    project_branch = root / "By-Project"
    if project_branch.is_dir():
        paper = next((path for path in _children(project_branch) if path.is_dir() and path.name.casefold() == "mechscape_paper"), None)
        project_branch = paper or project_branch
    roots = [path for path in (root / "By-Tissue", project_branch) if path.is_dir()]
    if not roots:
        roots = [root]
    for branch in roots:
        for folder, _files in _walk(branch, 6):
            children = [item for item in _children(folder) if item.is_dir() and not _skip(item)]
            modalities = [(child, _modality(child.name)) for child in children]
            afm = [child for child, modality in modalities if modality == "mechanomics"]
            if not afm:
                continue
            relative = folder.relative_to(root)
            parts = relative.parts
            group = next((part for part in parts if part.lower().startswith("group_")), "")
            study_parts = list(parts[:-1])
            if group in study_parts:
                study_parts = study_parts[:study_parts.index(group)]
            study_path = "/".join(study_parts)
            study_name = study_parts[-1] if study_parts else "Samples"
            if branch.name == "By-Tissue":
                study_path, study_name = "By-Tissue", "Tissue atlas"
            coarse = all(child.name != "spatial_mechanomics" and re.match(r"spatial_mechanomics[-_]", child.name, re.I) for child in afm)
            shared = [child for child, modality in modalities if modality in {"spatial_transcriptomics", "spatial_metabolomics"}
                      and _normal(child.name) in {"spatial-transcriptomics", "spatial-transcriptonics", "spatial-metabolomics"}]
            is_multisample = bool(shared) and coarse
            if is_multisample:
                indexed: dict[str, SampleManifest] = {}
                for child in afm:
                    name = re.sub(r"^spatial_mechanomics[-_]", "", child.name, flags=re.I)
                    sample = SampleManifest(id=_identity(child.relative_to(root).as_posix()), name=name,
                                            study_id=_identity(relative.as_posix()), study_name=folder.name,
                                            acquisitions=[_source(root, child, "mechanomics")])
                    indexed[_normal(name)] = sample
                for shared_folder in shared:
                    modality = _modality(shared_folder.name)
                    candidates = ([item for item in _children(shared_folder) if item.is_dir() and not _skip(item)]
                                  if modality == "spatial_transcriptomics" else
                                  [item for item in _children(shared_folder) if item.is_file() and item.suffix.lower() == ".csv" and "root mean square" not in item.name.casefold()])
                    for candidate in candidates:
                        if modality == "spatial_transcriptomics" and not (candidate / "filtered_feature_bc_matrix.h5").is_file():
                            continue
                        name = candidate.name if candidate.is_dir() else candidate.stem
                        key = _normal(name)
                        if key not in indexed:
                            indexed[key] = SampleManifest(id=_identity(candidate.relative_to(root).as_posix()), name=name,
                                study_id=_identity(relative.as_posix()), study_name=folder.name)
                        indexed[key].acquisitions.append(_source(root, candidate, modality, basis="sample_name_match"))
                samples.extend(indexed.values())
            else:
                sources = [_source(root, child, modality) for child, modality in modalities if modality is not None]
                samples.append(SampleManifest(id=_identity(relative.as_posix()), name=folder.name,
                    study_id=_identity(study_path), study_name=study_name, group=group,
                    tissue=folder.name.replace("Sham_", "").replace("MI ", "").replace("_", " ").title(), acquisitions=sources))
    return sorted(samples, key=lambda sample: (sample.study_name.casefold(), sample.group, sample.name.casefold(), sample.id))


def _manifest(root: Path, sample_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{16}", sample_id):
        raise ValueError("Invalid sample ID")
    return root / "catalog/samples" / sample_id / "sample.yaml"


def catalog_owner(root: Path) -> Path:
    """Subfolder browsing is a scoped view, not a second identity namespace."""
    for parent in root.parents:
        if any((parent / branch).is_dir() and root.is_relative_to(parent / branch)
               for branch in ("By-Tissue", "By-Project")):
            return parent
    return root


def _sample_project_root(root: Path, sample: SampleManifest) -> Path | None:
    from mechscape.io.project_root import sample_directory
    primary = next((source for source in sample.acquisitions if source.modality == "mechanomics"), None)
    if primary is None or not source_path(root, primary.path).is_dir():
        return None
    binding = SampleBinding(manifest_path="", dataset_root=str(root), acquisition_id=primary.id, sample=sample)
    return sample_directory(source_path(root, primary.path), binding)


def _canonical_sample(root: Path, sample: SampleManifest, fallback: Path | None) -> tuple[SampleManifest, Path | None]:
    home = _sample_project_root(root, sample)
    path = home / "sample.yaml" if home else None
    if path and path.is_file():
        data_root, canonical = load_sample(path)
        if data_root == root and canonical.id == sample.id:
            return canonical, path
    return sample, fallback


def write_catalog(root: str | Path) -> dict:
    """Materialize metadata only; never move, rename, or edit source datasets."""
    from mechscape.preprocess.curve_workflow import atomic_json

    root = Path(root).expanduser().resolve()
    owner = catalog_owner(root)
    if owner != root:
        return write_catalog(owner)
    samples = discover_samples(root)
    previous_by_source = {}
    index_path = root / "catalog/library.yaml"
    if index_path.exists():
        index = LibraryManifest.model_validate(_read_yaml(index_path))
        for previous, _ in _catalog_records(root, index)[0]:
            for source in previous.acquisitions:
                previous_by_source.setdefault(source.path.casefold(), []).append(previous)
    for index, sample in enumerate(samples):
        primary = next((source for source in sample.acquisitions if source.modality == "mechanomics"), sample.acquisitions[0])
        # Preserve identity when a case-insensitive filesystem reports a folder
        # using different spelling. samefile prevents merging case-distinct
        # source folders on a case-sensitive volume.
        previous = next((old for old in previous_by_source.get(primary.path.casefold(), [])
            if any(source.path.casefold() == primary.path.casefold()
                   and source_path(root, source.path).exists()
                   and source_path(root, source.path).samefile(root / primary.path)
                   for source in old.acquisitions)), None)
        if previous:
            sample.id = previous.id
            sample.study_id = previous.study_id
            for source in sample.acquisitions:
                old = next((item for item in previous.acquisitions if item.path.casefold() == source.path.casefold()
                    and source_path(root, item.path).exists() and source_path(root, item.path).samefile(root / source.path)), None)
                if old:
                    source.id = old.id
        _, canonical_path = _canonical_sample(root, sample, None)
        path = canonical_path or _manifest(root, sample.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            previous_root, previous = load_sample(path)
            if previous_root != root or previous.id != sample.id:
                raise ValueError("Existing sample manifest has a conflicting identity")
            known = {source.id: source for source in previous.acquisitions}
            for source in sample.acquisitions:
                if source.id in known:
                    known[source.id].path = source.path
                    known[source.id].projects = source.projects
                    known[source.id].images = source.images
                else:
                    previous.acquisitions.append(source)
            sample = previous
        samples[index] = sample
        payload = {"dataset_root": Path(os.path.relpath(root, path.parent)).as_posix(), "sample": sample.model_dump(mode="json")}
        _atomic_yaml(path, payload)
    studies = {}
    for sample in samples:
        study = studies.setdefault(sample.study_id, {"id": sample.study_id, "name": sample.study_name, "samples": [], "reference_sources": []})
        _, canonical_path = _canonical_sample(root, sample, None)
        study["samples"].append((canonical_path or _manifest(root, sample.id)).relative_to(root).as_posix())
    for folder, _ in _walk(root / "By-Project", 6) if (root / "By-Project").is_dir() else []:
        if _normal(folder.name) in {"single-cell", "single-cell-dataset"}:
            parents = {sample.study_id for sample in samples if any(source.modality == "mechanomics"
                and source_path(root, source.path).is_relative_to(folder.parent) for source in sample.acquisitions)}
            for parent_id in parents:
                studies[parent_id]["reference_sources"].append(_source(root, folder, "single_cell").model_dump(mode="json") | {"relationship": "reference"})
    for study in studies.values():
        _atomic_yaml(root / "catalog/studies" / study["id"] / "study.yaml", {"schema_version": "1.0", **study})
    _atomic_yaml(root / "catalog/library.yaml", {"schema_version": "1.0", "samples": [path for study in studies.values() for path in study["samples"]],
        "studies": [f"catalog/studies/{identity}/study.yaml" for identity in studies]})
    report = {"samples": len(samples), "studies": len(studies), "acquisitions": sum(len(sample.acquisitions) for sample in samples), "source_files_modified": 0}
    atomic_json(root / "catalog/discovery-report.json", report)
    return report


def _atomic_yaml(path: Path, payload: dict) -> None:
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            yaml.safe_dump(payload, handle, sort_keys=False, allow_unicode=True)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read_yaml(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"Manifest not found: {path}")
    if path.stat().st_size > 2_000_000:
        raise ValueError(f"Manifest exceeds 2 MB: {path}")
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed manifest YAML: {path.name}") from exc


def load_sample(manifest_path: str | Path) -> tuple[Path, SampleManifest]:
    path = Path(manifest_path).expanduser().resolve()
    payload = _read_yaml(path)
    if not isinstance(payload, dict) or set(payload) != {"dataset_root", "sample"}:
        raise ValueError("Expected a sample manifest with dataset_root and sample")
    root = (path.parent / str(payload["dataset_root"])).resolve()
    sample = SampleManifest.model_validate(payload["sample"])
    for source in sample.acquisitions:
        source_path(root, source.path)
        for reference in [*source.images, *source.projects]:
            source_path(root, reference)
    return root, sample


def bind_sample(manifest_path: str, acquisition_id: str, source_folder: str | Path | None = None) -> SampleBinding:
    root, sample = load_sample(manifest_path)
    acquisition = next((item for item in sample.acquisitions if item.id == acquisition_id and item.modality == "mechanomics"), None)
    if acquisition is None:
        raise ValueError("Choose a mechanomics acquisition from this sample")
    if source_folder is not None and source_path(root, acquisition.path) != Path(source_folder).expanduser().resolve():
        raise ValueError("Selected sample acquisition does not match the AFM source folder")
    return SampleBinding(manifest_path=str(Path(manifest_path).resolve()), dataset_root=str(root), acquisition_id=acquisition.id, sample=sample)


def _catalog_records(root: Path, index: LibraryManifest) -> tuple[list[tuple[SampleManifest, Path | None]], list[str]]:
    records, warnings = [], []
    for reference in index.samples:
        path = source_path(root, reference)
        try:
            data_root, sample = load_sample(path)
        except FileNotFoundError:
            warnings.append(f"Catalog references a missing sample manifest: {path}. Save catalog to repair the index.")
            continue
        if data_root != root:
            raise ValueError("Sample manifest belongs to a different dataset root")
        records.append((sample, path))
    if warnings:
        # Recover by exact discovery identity/acquisition path, never by a tissue name.
        known_ids = {sample.id for sample, _ in records}
        known_sources = {source_path(root, source.path) for sample, _ in records
                         for source in sample.acquisitions if source.modality == "mechanomics"}
        for sample in discover_samples(root):
            if sample.id in known_ids or any(source_path(root, source.path) in known_sources
                    for source in sample.acquisitions if source.modality == "mechanomics"):
                continue
            path = _manifest(root, sample.id)
            if path.is_file():
                data_root, previous = load_sample(path)
                if data_root != root or previous.id != sample.id:
                    raise ValueError("Existing sample manifest has a conflicting identity")
                sample = previous
            else:
                path = None
            records.append((sample, path))
            known_ids.add(sample.id)
            known_sources.update(source_path(root, source.path) for source in sample.acquisitions
                                 if source.modality == "mechanomics")
    return records, warnings


def catalog(root: str | Path | None = None) -> dict:
    root = Path(root).expanduser().resolve() if root else find_sample_root()
    if root is None:
        return {"root": "", "samples": [], "warnings": ["Choose a dataset folder to browse samples."]}
    owner = catalog_owner(root)
    if owner != root:
        collection = catalog(owner)
        return {**collection, "root": str(root), "samples": [sample for sample in collection["samples"]
            if any(Path(source["source_path"]).is_relative_to(root) for source in sample["acquisitions"])]}
    index = root / "catalog/library.yaml"
    records = []
    warnings = []
    references = {}
    if index.exists():
        payload = LibraryManifest.model_validate(_read_yaml(index))
        records, warnings = _catalog_records(root, payload)
        for reference in payload.studies:
            study_path = source_path(root, reference)
            study = StudyManifest.model_validate(_read_yaml(study_path))
            for source in study.reference_sources:
                source_path(root, source.path)
            references[study.id] = [source.model_dump(mode="json") for source in study.reference_sources]
    else:
        records = [(sample, None) for sample in discover_samples(root)]
    if len({sample.id for sample, _ in records}) != len(records):
        raise ValueError("Duplicate sample identities in catalog")
    rows = []
    for sample, path in records:
        sample, path = _canonical_sample(root, sample, path)
        row = sample.model_dump(mode="json")
        row["manifest_path"] = str(path) if path else ""
        home = _sample_project_root(root, sample)
        row["project_root"] = str(home) if home else ""
        row["project_path"] = ""
        row["project_acquisition_id"] = ""
        if home and (home / "project.yaml").exists():
            from mechscape.io.project_root import root_document
            document = root_document(home)
            if document and document[1]["sample_project"]["sample_uid"] == sample.id:
                row["project_path"] = str(home)
                row["project_acquisition_id"] = document[1]["sample_project"]["acquisition_id"]
        row["reference_sources"] = references.get(sample.study_id, [])
        for source in row["acquisitions"]:
            source["source_path"] = str(source_path(root, source["path"]))
            source["available"] = Path(source["source_path"]).exists()
            source["project_paths"] = [str(source_path(root, item)) for item in source["projects"] if source_path(root, item).exists()]
            folder = Path(source["source_path"])
            if source["modality"] == "mechanomics" and folder.is_dir():
                source["project_paths"] = sorted(set(source["project_paths"]) | {str(item) for item in folder.glob("*.mscape.zarr") if item.is_dir() and not item.name.startswith(".")})
            source["image_paths"] = [str(source_path(root, item)) for item in source["images"] if source_path(root, item).is_file()]
        rows.append(row)
    if not index.exists():
        warnings.append("This folder has not been cataloged. Save the sample catalog before linking projects.")
    if index.exists() and any(source["modality"] == "mechanomics" and not source["available"]
                              for row in rows for source in row["acquisitions"]):
        warnings.append("Cataloged acquisition folders are missing or have moved. Save catalog to rescan the current folder layout.")
    return {"root": str(root), "samples": rows, "warnings": warnings}


def update_sample(manifest_path: str, changes: dict) -> SampleManifest:
    root, sample = load_sample(manifest_path)
    allowed = {"name", "tissue", "group", "specimen_id", "section_id", "condition", "notes"}
    if set(changes) - allowed:
        raise ValueError("Only sample metadata can be changed")
    updated = SampleManifest.model_validate({**sample.model_dump(), **changes})
    path = Path(manifest_path).resolve()
    _atomic_yaml(path, {"dataset_root": os.path.relpath(root, path.parent).replace("\\", "/"), "sample": updated.model_dump(mode="json")})
    return updated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Discover sample sources without moving scientific data")
    parser.add_argument("root", type=Path)
    parser.add_argument("--write", action="store_true", help="Create metadata-only sample and study manifests")
    args = parser.parse_args()
    print(json.dumps(write_catalog(args.root) if args.write else catalog(args.root), indent=2))
