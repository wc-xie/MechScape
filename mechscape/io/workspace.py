"""Small, atomically-written project workspace state next to the Zarr store."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from mechscape.server.contracts import WorkspaceDocument


def workspace_path(store_path: str | Path) -> Path:
    from mechscape.io.project_root import project_root_for_store
    store = Path(store_path)
    root = project_root_for_store(store)
    if root:
        return root / "workspace.json"
    if store.parent.name.endswith(".mscape-project"):
        return store.parent / "workspace.json"
    return store.with_name(f"{store.name}.workspace.json")


def load_workspace(store_path: str | Path) -> WorkspaceDocument:
    path = workspace_path(store_path)
    if not path.exists():
        return WorkspaceDocument()
    try:
        document = WorkspaceDocument.model_validate_json(path.read_text(encoding="utf-8"))
        if document.schema_version in {"1.0", "1.1"}:
            document.schema_version = "1.2"
        return document
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid MechScape workspace state at {path}: {exc}") from exc


def excluded_niche_ids(store_path: str | Path) -> set[str]:
    return {niche for group in load_workspace(store_path).groups if group.excluded for niche in group.niche_ids}


def save_workspace(store_path: str | Path, document: WorkspaceDocument) -> Path:
    return write_workspace(workspace_path(store_path), document)


def write_workspace(path: Path, document: WorkspaceDocument) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = document.model_dump_json(indent=2)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return path
