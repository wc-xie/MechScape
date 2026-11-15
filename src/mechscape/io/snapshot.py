"""Portable, immutable MechScape snapshot archives."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from mechscape.io.curves import _resolve_source
from mechscape.io.store import remove_appledouble_files
from mechscape.io.workspace import load_workspace, workspace_path
from mechscape.models.project import utc_now


SNAPSHOT_SCHEMA = "1.0"


def create_snapshot(store, output: str | Path, *, compact: bool = False) -> Path:
    target = Path(output)
    if target.suffix.lower() != ".mscape":
        target = target.with_suffix(".mscape")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.tmp")
    if temp.exists():
        temp.unlink()

    manifest = {
        "schema_version": SNAPSHOT_SCHEMA,
        "created_at": utc_now(),
        "sample_id": store.sample_id,
        "compact": compact,
        "store": "data.mscape.zarr",
        # Compact snapshots intentionally keep linked acquisitions outside the
        # archive.  Preserve the store they were exported from so reopening a
        # snapshot on the same machine can still relocate stale absolute raw
        # paths after an SMB share or project folder has moved.
        "source_store": str(store.path.resolve()),
        "plugin_dependencies": [item.model_dump() for item in load_workspace(store.path).plugin_dependencies],
    }
    with ZipFile(temp, "w", allowZip64=True) as archive:
        archive.writestr("snapshot.json", json.dumps(manifest, indent=2), compress_type=ZIP_DEFLATED)
        for path in store.path.rglob("*"):
            relative = path.relative_to(store.path)
            if compact and relative.parts[:2] == ("preprocessing", "raw"):
                continue
            if path.is_file() and not any(part.startswith("._") for part in relative.parts):
                archive.write(path, Path("data.mscape.zarr") / path.relative_to(store.path), ZIP_STORED)
        state_path = workspace_path(store.path)
        if state_path.exists():
            archive.write(state_path, "workspace.json", ZIP_DEFLATED)
        # Portable execution history is metadata only, never Python/plugin code.
        from mechscape.io.locking import runtime_path
        runtime = runtime_path(store.path)
        completed = set()
        for path in (runtime / "runs").glob("*.json"):
            if path.name.startswith("._") or path.name.endswith(".events.json"):
                continue
            record = json.loads(path.read_text())
            if record.get("status") in {"done", "failed", "cancelled", "skipped", "interrupted"}:
                completed.add(path.stem)
                archive.write(path, Path("sdk/runs") / path.name, ZIP_DEFLATED)
        for identifier in completed:
            for folder, filename in [("runs", identifier + ".events.json"), ("pipelines", identifier + ".json")]:
                path = runtime / folder / filename
                if path.is_file():
                    archive.write(path, Path("sdk") / folder / filename, ZIP_DEFLATED)
        if not compact and "mech" in store.sdata.tables:
            seen: set[Path] = set()
            for _, row in store.sdata.tables["mech"].obs.iterrows():
                source = _resolve_source(store, row)
                if source is not None and source not in seen:
                    archive.write(source, Path("raw") / source.name, ZIP_STORED)
                    seen.add(source)
    temp.replace(target)
    return target


def extract_snapshot(snapshot: str | Path, destination: str | Path) -> Path:
    source = Path(snapshot)
    if not source.is_file():
        raise FileNotFoundError(f"snapshot does not exist: {source}")
    target = Path(destination)
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(source, "r") as archive:
        names = archive.namelist()
        if "snapshot.json" not in names:
            raise ValueError("not a MechScape snapshot: snapshot.json is missing")
        root = target.resolve()
        for member in archive.infolist():
            resolved = (target / member.filename).resolve()
            if root not in resolved.parents and resolved != root:
                raise ValueError(f"unsafe path in snapshot: {member.filename}")
        archive.extractall(target)
    store_path = target / "data.mscape.zarr"
    if not store_path.exists():
        shutil.rmtree(target, ignore_errors=True)
        raise ValueError("snapshot does not contain data.mscape.zarr")
    archived_workspace = target / "workspace.json"
    restored_workspace = workspace_path(store_path)
    if archived_workspace.exists() and archived_workspace != restored_workspace:
        restored_workspace.parent.mkdir(parents=True, exist_ok=True)
        archived_workspace.replace(restored_workspace)
    remove_appledouble_files(store_path)
    retained = target / "sdk"
    if retained.is_dir():
        from mechscape.io.locking import runtime_path
        for folder in ("runs", "pipelines"):
            source = retained / folder
            if source.is_dir():
                destination = runtime_path(store_path) / folder
                destination.mkdir(parents=True, exist_ok=True)
                for record in source.glob("*.json"):
                    if not record.name.startswith("._"):
                        shutil.copyfile(record, destination / record.name)
    return store_path
