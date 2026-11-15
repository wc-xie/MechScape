"""Read-only discovery and validation for the desktop import wizard."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from mechscape.io.jpk import (
    enumerate_jpk_files,
    find_processed_dir,
    find_processed_tsv,
    read_jpk_meta,
)
from mechscape.io.optical_cal import MergeParams, estimate_merge_memory_gb
from mechscape.io.qi import (
    discover_qi_rois,
    is_qi_acquisition_path,
    qi_folder_candidates,
)
from mechscape.io.scans import discover_scan_collections
from mechscape.io.store import is_zarr_store


def validate_sample_id(value: str) -> str:
    """Return a filename-safe display name without silently rewriting it."""
    sample_id = value.strip()
    if not sample_id:
        raise ValueError("Project name cannot be empty")
    if sample_id in {".", ".."} or any(char in sample_id for char in ("/", "\\", "\0")):
        raise ValueError("Project name cannot contain a path separator")
    return sample_id


def inspect_import(
    source_folder: str | Path,
    *,
    sample_id: str = "",
    sample_manifest: str = "",
    acquisition_id: str = "",
    tiling_folder: str | Path | None = None,
    base_dir: str | Path | None = None,
    qi_folder: str | Path | None = None,
    import_qi: bool = True,
    output_resolution: str | float = "auto",
    overlap_handling: str = "last",
    processing_mode: str = "workflow",
    processed_dir: str | Path | None = None,
    selected_collection_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Inspect one raw experiment without creating or changing project files."""
    source = Path(source_folder).expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"Raw data folder does not exist: {source}")

    from mechscape.samples import bind_sample, mechanomics_folders
    validate_raw_folder(source)
    binding = bind_sample(sample_manifest, acquisition_id) if sample_manifest else None
    afm_children = mechanomics_folders(source)
    if afm_children and (not base_dir or Path(base_dir).expanduser().resolve() == source):
        selected_source = next((Path(binding.dataset_root) / item.path for item in binding.sample.acquisitions
                                if item.id == binding.acquisition_id), None) if binding else None
        if selected_source in afm_children:
            source = selected_source.resolve()
        elif len(afm_children) > 1:
            raise ValueError("This sample contains several AFM acquisition folders. Choose one acquisition in Browse samples; their coordinate frames must not be merged automatically.")
        else:
            source = afm_children[0].resolve()

    if sample_manifest:
        bind_sample(sample_manifest, acquisition_id, source)

    if binding is None:
        from mechscape.io.project_root import binding_for_source
        binding = binding_for_source(source)

    name = validate_sample_id(sample_id or (binding.sample.name if binding else source.name))
    requested_base = Path(base_dir).expanduser().resolve() if base_dir else source
    base = source if requested_base == Path(source_folder).expanduser().resolve() else requested_base
    if not base.is_dir():
        raise ValueError(f"AFM base folder does not exist: {base}")
    if sample_manifest:
        bind_sample(sample_manifest, acquisition_id, base)
    elif binding and base != source:
        raise ValueError("Choose the selected AFM acquisition as the raw source folder")

    candidates = _tiling_candidates(source)
    selected_tiling = Path(tiling_folder).expanduser().resolve() if tiling_folder else (
        candidates[0] if candidates else None
    )
    if selected_tiling is not None and not selected_tiling.is_dir():
        raise ValueError(f"Optical tiling folder does not exist: {selected_tiling}")
    if selected_tiling is not None and selected_tiling not in candidates:
        candidates = [selected_tiling, *candidates]

    qi_candidates = qi_folder_candidates(source)
    selected_qi = Path(qi_folder).expanduser().resolve() if qi_folder else (
        qi_candidates[0] if qi_candidates else None
    )
    if selected_qi is not None and not selected_qi.is_dir():
        raise ValueError(f"High-resolution QI folder does not exist: {selected_qi}")
    if selected_qi is not None and selected_qi not in qi_candidates:
        qi_candidates = [selected_qi, *qi_candidates]

    all_jpk_paths = [
        path for path in enumerate_jpk_files(base)
        if path.suffix.lower() in {".jpk-force-map", ".jpk-qi-data"}
    ]
    jpk_paths = all_jpk_paths
    metadata = [read_jpk_meta(path) for path in jpk_paths]
    positioned = [item for item in metadata if item.has_position]
    explicit_processed = Path(processed_dir).expanduser().resolve() if processed_dir and processing_mode == "jpk_tsv" else None
    if explicit_processed is not None and not explicit_processed.is_dir():
        raise ValueError(f"Processed TSV folder does not exist: {explicit_processed}")
    processed_dir = explicit_processed or find_processed_dir(base)
    matched_tsv = [
        find_processed_tsv(path, processed_dir)
        for path in jpk_paths
    ]
    n_processed = sum(
        tsv is not None for item, tsv in zip(metadata, matched_tsv) if item.has_position
    )

    scan_discovery = discover_scan_collections(
        base,
        paths=jpk_paths,
        metadata=metadata,
        processed_paths=matched_tsv,
        processed_dir=explicit_processed,
    )
    selected_scans = [item for collection in scan_discovery.collections
                      if not selected_collection_ids or collection.id in selected_collection_ids
                      for item in collection.acquisitions]
    tsv_issues: list[str] = []
    if processing_mode == "jpk_tsv":
        from mechscape.io.scans import processed_tsv_issues
        if explicit_processed is None:
            tsv_issues = ["Choose a JPK processed TSV folder."]
        else:
            tsv_issues = processed_tsv_issues(selected_scans)
        n_processed = sum(item.processed and item.positioned for item in scan_discovery.acquisitions)
    scan_collections = [collection.to_inspection() for collection in scan_discovery.collections]
    scan_counts = scan_discovery.counts()
    qi_acquisitions = [
        acquisition
        for collection in scan_discovery.collections if collection.method == "qi"
        for acquisition in collection.acquisitions
    ]
    qi_counts = {
        "n_qi_rois": len(qi_acquisitions),
        "n_qi_positioned": sum(item.positioned for item in qi_acquisitions),
        "n_qi_processed": sum(item.processed for item in qi_acquisitions),
        "n_qi_unplaced": sum(not item.positioned for item in qi_acquisitions),
    }
    qi_warnings: list[str] = list(scan_discovery.warnings)

    n_tiles = 0
    canvas_px: Optional[list[int]] = None
    estimated_gb: Optional[float] = None
    estimate_error = ""
    if selected_tiling is not None:
        n_tiles = sum(
            1
            for path in selected_tiling.rglob("optical-calibration-*.jpk-opt-cal")
            if not path.name.startswith("._")
        )
        try:
            estimate = estimate_merge_memory_gb(
                selected_tiling,
                MergeParams(
                    overlap_handling=overlap_handling,  # type: ignore[arg-type]
                    output_resolution=output_resolution,  # type: ignore[arg-type]
                ),
            )
            n_tiles = int(estimate.get("n_tiles", n_tiles))
            canvas_px = [int(value) for value in estimate.get("canvas_px", ())]
            estimated_gb = float(estimate["estimated_gb"])
        except Exception as exc:  # preflight should report a bad tile, not crash the wizard
            estimate_error = f"Could not read the optical calibration metadata: {exc}"

    from mechscape.io.project_root import import_destination, sample_directory
    errors: list[str] = []
    errors.extend(tsv_issues[:20])
    if selected_collection_ids and set(selected_collection_ids) - {collection.id for collection in scan_discovery.collections}:
        errors.append("Selected scan collections changed. Review the collection selection.")
    project_root = sample_directory(source, binding)
    try:
        destination = import_destination(source, binding)
    except ValueError as exc:
        destination = project_root / "data.mscape.zarr"
        errors.append(str(exc))
    staging = sorted(
        (
            path for path in destination.parent.glob(f".{destination.name}.importing-*.zarr")
            if path.is_dir() and not path.name.startswith("._")
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if destination.exists():
        existing_state = "project" if is_zarr_store(destination) else "conflict"
    elif any(is_zarr_store(path) for path in staging):
        existing_state = "partial"
    else:
        existing_state = "new"

    warnings: list[str] = []
    warnings.extend(qi_warnings)
    if not candidates:
        errors.append("No tiling folder was found. Choose the folder containing optical calibration tiles.")
    elif len(candidates) > 1 and tiling_folder is None:
        warnings.append("Several tiling folders were found. The first one is selected; review it below.")
    if selected_tiling is not None and not n_tiles:
        errors.append("The selected tiling folder contains no optical calibration files.")
    if estimate_error:
        errors.append(estimate_error)
    if not jpk_paths:
        errors.append("No JPK force-map or QI acquisitions were found under the AFM base folder.")
    elif not positioned:
        warnings.append("The scans have no sample-surface positions and will remain available in local coordinates.")
    elif len(positioned) < len(jpk_paths):
        warnings.append(
            f"{len(jpk_paths) - len(positioned)} acquisition(s) have no usable position and will remain local-only."
        )
    missing = max(0, len(positioned) - n_processed)
    if missing:
        warnings.append(
            f"{missing} positioned acquisition(s) have no processed TSV. Their pixel grids will be imported with empty values."
        )
    if import_qi and qi_counts["n_qi_unplaced"]:
        warnings.append(
            f"{qi_counts['n_qi_unplaced']} QI image(s) have no raw stage position. "
            "They will remain available in the Unplaced section."
        )
    if existing_state == "project":
        errors.append("A project already exists at the destination. Choose a new project name for this import.")
    elif existing_state == "partial":
        warnings.append("An interrupted import was found. Completed stages will be reused when possible.")
    elif existing_state == "conflict":
        errors.append("The destination exists but is not a valid MechScape project. Choose another project name.")
    if _is_external_or_network_path(source):
        warnings.append(
            "This folder is on an external or network volume. Import is allowed; keep it connected until processing finishes."
        )

    return {
        "source_folder": str(source),
        "sample_id": name,
        "sample_binding": binding.model_dump(mode="json") if binding else None,
        "destination": str(destination),
        "project_root": str(project_root),
        "tiling_candidates": [str(path) for path in candidates],
        "tiling_folder": str(selected_tiling) if selected_tiling else "",
        "base_dir": str(base),
        "qi_candidates": [str(path) for path in qi_candidates],
        "qi_folder": str(selected_qi) if selected_qi else "",
        "import_qi": bool(qi_acquisitions),
        "processed_dir": str(processed_dir) if processed_dir else "",
        "processing_mode": processing_mode,
        "tsv_validation": {"total": len(selected_scans), "matched": sum(item.processed for item in selected_scans), "issues": tsv_issues},
        "n_tiles": n_tiles,
        "canvas_px": canvas_px,
        "estimated_gb": estimated_gb,
        "n_acquisitions": len(jpk_paths),
        "n_positioned": len(positioned),
        "n_processed": n_processed,
        "n_missing_processed": missing,
        "scan_collections": scan_collections,
        **scan_counts,
        **qi_counts,
        "existing_state": existing_state,
        "resumable": existing_state == "partial",
        "warnings": warnings,
        "errors": errors,
        "can_start": not errors,
    }


def compatible_staging_path(destination: Path, source_folder: Path) -> Optional[Path]:
    """Find the newest readable interrupted import belonging to this source."""
    from mechscape.io.store import MechStore

    paths = sorted(
        (
            path for path in destination.parent.glob(f".{destination.name}.importing-*.zarr")
            if path.is_dir() and not path.name.startswith("._") and is_zarr_store(path)
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    expected = str(source_folder.resolve())
    for path in paths:
        try:
            store = MechStore.open(path)
            recorded = str(store.manifest.get("_import_source", ""))
            if not recorded or str(Path(recorded).resolve()) == expected:
                return path
        except Exception:
            continue
    return None


def validate_raw_folder(source: Path) -> None:
    """A collection is not an experiment, even when all scans have coordinates."""
    from mechscape.samples import discover_samples, mechanomics_folders
    if source.name.lower().startswith("spatial_mechanomics"):
        return
    if mechanomics_folders(source):
        return
    if discover_samples(source):
        raise ValueError("This folder contains sample folders. Choose one biological sample or its AFM acquisition in Browse samples; a study cannot be imported as one coordinate frame.")


def _tiling_candidates(source: Path) -> list[Path]:
    """Find tiling folders near the experiment root while pruning generated output."""
    found: list[Path] = []
    source_depth = len(source.parts)
    for root, dirs, _files in os.walk(source):
        current = Path(root)
        depth = len(current.parts) - source_depth
        dirs[:] = [
            name for name in dirs
            if not name.startswith(".")
            and not name.startswith("._")
            and not name.endswith(".zarr")
            and "processed" not in name.lower()
        ]
        for name in list(dirs):
            if name.lower().startswith("tiling-"):
                found.append(current / name)
                dirs.remove(name)
        if depth >= 2:
            dirs.clear()
    # Keep the logical path below ``source``. This also supports read-only real
    # datasets exposed through symlinks in disposable validation folders.
    unique = set(path.absolute() for path in found)
    return sorted(
        unique,
        key=lambda path: (len(path.relative_to(source).parts), str(path).lower()),
    )


def _is_external_or_network_path(path: Path) -> bool:
    """Best-effort warning only; external filesystems are intentionally allowed."""
    resolved = path.resolve()
    try:
        resolved.relative_to(Path("/Volumes"))
        return True
    except ValueError:
        return False
