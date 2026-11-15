"""Discovery helpers for the external MechScape research dataset.

The dataset is a FAIR/RO-Crate package with source data below ``data/`` and
derived cross-modality outputs below ``results/``.  Keeping layout discovery in
one place avoids baking repository-relative paths into the CLI, server, and
tests.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

DATA_ROOT_ENV = "MECHSCAPE_DATA_ROOT"


def is_dataset_root(path: str | Path) -> bool:
    """Return whether *path* has the current RO-Crate dataset layout."""
    root = Path(path).expanduser()
    return (
        root.is_dir()
        and (root / "ro-crate-metadata.json").is_file()
        and (root / "data").is_dir()
        and (root / "metadata").is_dir()
        and (root / "results").is_dir()
    )


@dataclass(frozen=True)
class DatasetLayout:
    """Validated paths in a MechScape dataset package."""

    root: Path

    @classmethod
    def from_root(cls, root: str | Path) -> "DatasetLayout":
        path = Path(root).expanduser().resolve()
        if not is_dataset_root(path):
            raise ValueError(f"not a MechScape RO-Crate dataset root: {path}")
        return cls(path)

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def results(self) -> Path:
        return self.root / "results"

    @property
    def metadata(self) -> Path:
        return self.root / "metadata"

    @property
    def mechanomics(self) -> Path:
        return self.data / "mechanomics"

    @property
    def mechanomics_core(self) -> Path:
        return self.mechanomics / "core"

    @property
    def mechanomics_collections(self) -> Path:
        return self.mechanomics / "collections"

    @property
    def integrated_results(self) -> Path:
        return self.results / "integrated"


def _candidate_roots(start: Optional[str | Path]) -> Iterable[Path]:
    configured = os.environ.get(DATA_ROOT_ENV)
    if configured:
        yield Path(configured).expanduser()

    package_root = Path(__file__).resolve().parents[1]
    try:
        working_root = Path(start).expanduser() if start is not None else Path.cwd()
    except OSError:
        working_root = package_root
    seeds = [working_root, package_root]
    for seed in seeds:
        try:
            seed = seed.resolve()
        except OSError:
            pass
        if seed.is_file():
            seed = seed.parent
        for parent in (seed, *seed.parents):
            yield parent
            yield parent / "omics_data"


def find_dataset_root(start: Optional[str | Path] = None) -> Optional[Path]:
    """Find the current dataset root, returning ``None`` when it is unavailable.

    ``MECHSCAPE_DATA_ROOT`` takes precedence.  Otherwise, discovery walks up
    from *start* (or the working directory) and from the installed source tree,
    checking both each directory and an ``omics_data`` child.
    """
    seen: set[Path] = set()
    for candidate in _candidate_roots(start):
        try:
            candidate = candidate.resolve()
        except OSError:
            pass
        if candidate in seen:
            continue
        seen.add(candidate)
        if is_dataset_root(candidate):
            return candidate
    return None


def find_dataset(start: Optional[str | Path] = None) -> Optional[DatasetLayout]:
    """Return the discovered, validated dataset layout if one is available."""
    root = find_dataset_root(start)
    return DatasetLayout(root) if root is not None else None
