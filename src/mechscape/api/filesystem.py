"""
Filesystem browsing for the web client's folder/file picker.

The browser cannot see the local filesystem; the local service can.  These
helpers list directories so the SPA can render a picker instead of asking the
user to type absolute paths.  localhost + token only.
"""

from __future__ import annotations

import os
import string
from pathlib import Path
from typing import Any

from mechscape.data_layout import find_dataset_root
from mechscape.io.store import is_zarr_store

# extensions worth showing alongside directories
_SHOW_FILES = {".yaml", ".yml", ".mscape", ".csv"}


def _kind(p: Path) -> str:
    try:
        if p.is_dir():
            if p.name.endswith(".mscape.zarr") or is_zarr_store(p):
                return "zarr_store"
            if p.name.startswith("tiling-"):
                return "tiling"
            if (p / "project.yaml").is_file():
                return "sample_project"
            return "dir"
        low = p.name.lower()
        if low.endswith("_omicslayer.yaml") or "omicslayer" in low:
            return "omicslayer_yaml"
        if p.suffix.lower() == ".mscape":
            return "snapshot"
        if p.name in ("project.yaml", "project.yml") or low.endswith(".project.yaml"):
            return "project_yaml"
        if p.suffix.lower() in (".yaml", ".yml"):
            return "yaml"
        return "file"
    except OSError:
        return "file"


def fs_roots() -> dict[str, Any]:
    roots: list[dict[str, str]] = []
    dataset_root = find_dataset_root()
    if dataset_root is None:
        from mechscape.samples import find_sample_root

        dataset_root = find_sample_root()
    if dataset_root is not None:
        roots.append({"name": "MechScape data", "path": _display_path(dataset_root)})
    home = Path.home()
    if dataset_root is None or home.resolve() != dataset_root:
        roots.append({"name": "Home", "path": _display_path(home)})
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            drive = Path(f"{letter}:/")
            if drive.exists():
                roots.append({"name": f"{letter}:", "path": f"{letter}:/"})
    else:
        roots.append({"name": "/", "path": "/"})
    return {"roots": roots, "sep": "/"}


def _display_path(path: str | Path) -> str:
    return str(path).replace("\\", "/")


def list_dir(path: str | Path) -> dict[str, Any]:
    p = Path(path).expanduser()
    try:
        p = p.resolve()
    except OSError:
        pass
    if not p.exists():
        raise FileNotFoundError(f"no such folder: {p}")
    if not p.is_dir():
        raise NotADirectoryError(f"not a folder: {p}")

    entries: list[dict[str, Any]] = []
    try:
        children = sorted(p.iterdir(), key=lambda c: (not _safe_is_dir(c), c.name.lower()))
    except PermissionError as exc:
        raise PermissionError(f"cannot read {p}: {exc}") from exc

    for child in children:
        is_dir = _safe_is_dir(child)
        if not is_dir and child.suffix.lower() not in _SHOW_FILES:
            continue
        if not is_dir and ".backup_" in child.name:
            continue
        if child.name.startswith((".", "._")):
            continue
        # don't descend into zarr stores when browsing
        if is_dir and child.name.endswith(".mscape.zarr"):
            entries.append(_entry(child, is_dir=True))
            continue
        entries.append(_entry(child, is_dir=is_dir))

    parent = str(p.parent).replace("\\", "/") if p.parent != p else None
    return {
        "path": str(p).replace("\\", "/"),
        "parent": parent,
        "name": p.name or str(p),
        "entries": entries,
    }


def _entry(p: Path, *, is_dir: bool) -> dict[str, Any]:
    return {
        "name": p.name,
        "path": str(p).replace("\\", "/"),
        "is_dir": is_dir,
        "kind": _kind(p),
    }


def _safe_is_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except OSError:
        return False
