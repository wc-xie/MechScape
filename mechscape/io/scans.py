"""General AFM scan discovery and pixel-level processed-data reading.

The older import path treated every JPK archive as one observation and had a
second, folder-name-driven path for high-resolution QI images.  This module
instead describes every acquisition as a small spatial raster and groups
compatible acquisitions into versioned scan collections.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal, Optional

import numpy as np
import pandas as pd

from mechscape.io.jpk import JpkFile, enumerate_jpk_files, extract_timestamp, read_jpk_meta

ScanMethod = Literal["qi", "microrheology", "force_map"]

CATALOG_VERSION = "2.1"
_FREQUENCY_BASE = "Oscillation Frequency [Hz]"
_SUFFIX = re.compile(r"\.(\d+)$")
_PROCESSED_RUN = re.compile(
    r"processed[-_](\d{4}[._-]\d{2}[._-]\d{2}[-_](?:\d{2}[._:]){2}\d{2}(?:[._]\d+)?)",
    flags=re.IGNORECASE,
)

# Raw TSV column -> (canonical quantity, canonical unit).  Unknown diagnostic
# columns remain available in the source file but do not become untyped
# analysis channels.
STATIC_COLUMNS: dict[str, tuple[str, str]] = {
    "Young's Modulus": ("young_modulus", "Pa"),
    "Young's Modulus [Pa]": ("young_modulus", "Pa"),
    "Adhesion [N]": ("adhesion", "N"),
    "Contact Point [m]": ("contact_point", "m"),
    "Contact Point Offset [m]": ("height", "m"),
    "Dissipation [J]": ("dissipation", "J"),
}

DYNAMIC_COLUMNS: dict[str, tuple[str, str]] = {
    "Youngs Modulus [Pa]": ("young_modulus", "Pa"),
    "Storage Modulus E' [Pa]": ("storage_modulus", "Pa"),
    "Loss Modulus E'' [Pa]": ("loss_modulus", "Pa"),
    "Loss Tan": ("loss_tangent", ""),
}

DISPLAY_NAMES = {
    "qi": "QI",
    "microrheology": "Microrheology",
    "force_map": "Force map",
}


def _base_name(value: str) -> str:
    return _SUFFIX.sub("", value)


def frequency_layer_key(frequency_hz: float) -> str:
    token = f"{float(frequency_hz):g}".replace("-", "m").replace(".", "p")
    return f"freq_{token}_hz"


def _safe_id(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return cleaned[:40] or "scan"


def scan_id(timestamp: str, path: Path) -> str:
    safe = re.sub(r"[^0-9A-Za-z]", "", timestamp)
    if safe:
        return f"scan_{safe}"
    digest = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:14]
    return f"scan_{digest}"


@dataclass
class ScanAcquisition:
    id: str
    timestamp: str
    raw_path: Path
    metadata: JpkFile
    source_label: str
    method: ScanMethod
    processed_tsv: Optional[Path] = None
    processed_image: Optional[Path] = None
    topography_image: Optional[Path] = None
    grid_x: int = 1
    grid_y: int = 1
    sampling_x_um: float = 0.0
    sampling_y_um: float = 0.0
    n_pixels: int = 1
    static_channels: list[str] = field(default_factory=list)
    dynamic_channels: list[str] = field(default_factory=list)
    frequencies_hz: list[float] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    processed_candidates: list[Path] = field(default_factory=list)

    @property
    def positioned(self) -> bool:
        return self.metadata.has_position

    @property
    def processed(self) -> bool:
        return self.processed_tsv is not None


@dataclass
class ScanCollection:
    id: str
    label: str
    source_label: str
    method: ScanMethod
    sampling_x_um: float
    sampling_y_um: float
    grid_x: int
    grid_y: int
    acquisitions: list[ScanAcquisition]
    warnings: list[str] = field(default_factory=list)

    def to_inspection(self) -> dict[str, Any]:
        channels = sorted({name for item in self.acquisitions for name in item.static_channels})
        dynamic = sorted({name for item in self.acquisitions for name in item.dynamic_channels})
        frequencies = sorted({value for item in self.acquisitions for value in item.frequencies_hz})
        # Large collections commonly share the same acquisition-level warning
        # (for example, every scan may be missing a processed TSV).  Repeating
        # it hundreds of times makes the Review step effectively unreadable,
        # so retain the information while summarizing identical messages.
        warning_counts: dict[str, int] = {}
        for item in self.acquisitions:
            for warning in item.warnings:
                warning_counts[warning] = warning_counts.get(warning, 0) + 1
        inspection_warnings = list(dict.fromkeys(self.warnings))
        for warning, count in warning_counts.items():
            message = warning if count == 1 else f"{count} acquisitions: {warning}"
            if message not in inspection_warnings:
                inspection_warnings.append(message)
        return {
            "id": self.id,
            "label": self.label,
            "source_label": self.source_label,
            "method": self.method,
            "sampling_x_um": self.sampling_x_um,
            "sampling_y_um": self.sampling_y_um,
            "grid_x": self.grid_x,
            "grid_y": self.grid_y,
            "n_acquisitions": len(self.acquisitions),
            "n_pixels": sum(item.n_pixels for item in self.acquisitions),
            "n_positioned": sum(item.positioned for item in self.acquisitions),
            "n_processed": sum(item.processed for item in self.acquisitions),
            "channels": channels,
            "dynamic_channels": dynamic,
            "frequencies_hz": frequencies,
            "warnings": inspection_warnings,
            "candidate_paths": [str(item.raw_path) for item in self.acquisitions],
            "include": True,
        }


@dataclass
class ScanDiscovery:
    root: Path
    collections: list[ScanCollection]
    warnings: list[str] = field(default_factory=list)

    @property
    def acquisitions(self) -> list[ScanAcquisition]:
        return [item for collection in self.collections for item in collection.acquisitions]

    def counts(self) -> dict[str, int]:
        acquisitions = self.acquisitions
        return {
            "n_scan_collections": len(self.collections),
            "n_scan_acquisitions": len(acquisitions),
            "n_scan_pixels": sum(item.n_pixels for item in acquisitions),
            "n_scan_positioned": sum(item.positioned for item in acquisitions),
            "n_scan_processed": sum(item.processed for item in acquisitions),
        }


@dataclass
class ScanPixels:
    frame: pd.DataFrame
    static: dict[str, np.ndarray]
    dynamic: dict[float, dict[str, np.ndarray]]
    units: dict[str, str]


def discover_scan_collections(
    base_dir: str | Path,
    *,
    paths: Optional[list[Path]] = None,
    metadata: Optional[list[JpkFile]] = None,
    processed_paths: Optional[list[Optional[Path]]] = None,
    processed_dir: Optional[Path] = None,
) -> ScanDiscovery:
    """Discover and group raw acquisitions without reading raw curve payloads.

    Optional concrete inputs keep the discovery testable and allow the import
    wizard to reuse its existing metadata/resolver hooks.
    """
    root = Path(base_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"AFM base folder does not exist: {root}")
    raw_paths = paths if paths is not None else enumerate_jpk_files(root)
    raw_paths = [Path(path) for path in raw_paths if Path(path).suffix.lower() in {".jpk-qi-data", ".jpk-force-map"}]
    metas = metadata if metadata is not None else [read_jpk_meta(path) for path in raw_paths]
    if len(metas) != len(raw_paths):
        raise ValueError("scan metadata count does not match the acquisition count")

    index = _processed_index(root)
    if processed_dir is not None:
        processed_dir = Path(processed_dir).expanduser().resolve()
        if not processed_dir.is_dir():
            raise ValueError(f"Processed TSV folder does not exist: {processed_dir}")
        index["tsv"] = _processed_index(processed_dir, include_all_tsv=True)["tsv"]
    acquisitions: list[ScanAcquisition] = []
    warnings: list[str] = []
    for offset, (path, meta) in enumerate(zip(raw_paths, metas)):
        timestamp = meta.timestamp or extract_timestamp(path.name)
        supplied = processed_paths[offset] if processed_paths is not None and processed_dir is None else None
        tsv_candidates = [supplied] if supplied is not None else list(index["tsv"].get(timestamp, []))
        tsv_candidates = [Path(item) for item in tsv_candidates if item is not None]
        expected_pixels = int(meta.grid_x or 0) * int(meta.grid_y or 0)
        tsv = _choose_processed(path, tsv_candidates, expected_rows=expected_pixels or None)
        header = _inspect_tsv(tsv) if tsv else {}
        method: ScanMethod = (
            "qi" if meta.kind == "qi-data"
            else "microrheology" if header.get("frequencies_hz")
            else "force_map"
        )
        # Instrument grid metadata is authoritative for the number of pixels.
        # Some processed TSVs contain sub-picometre coordinate jitter around
        # zero, which otherwise creates a spurious extra row after uniquing.
        grid_x = int(meta.grid_x or header.get("grid_x") or 1)
        grid_y = int(meta.grid_y or header.get("grid_y") or 1)
        sampling_x = float(header.get("sampling_x_um") or _fallback_sampling(meta.scan_w_um, grid_x))
        sampling_y = float(header.get("sampling_y_um") or _fallback_sampling(meta.scan_h_um, grid_y))
        item_warnings: list[str] = []
        if not meta.has_position:
            item_warnings.append("No usable sample-surface position; the scan remains local-only.")
        if tsv is None:
            item_warnings.append("No processed TSV; the pixel grid is imported with empty mechanical values.")
        if len(tsv_candidates) > 1:
            item_warnings.append("Several processed results matched; the newest complete run was selected.")
        if sampling_x <= 0 or sampling_y <= 0:
            item_warnings.append("Sampling could not be measured; scan-size/grid fallback was unavailable.")
        processed_images = index["processed_image"].get(timestamp, [])
        topography_images = index["topography_image"].get(timestamp, [])
        source_label = _source_label(root, path)
        acquisitions.append(
            ScanAcquisition(
                id=scan_id(timestamp, path),
                timestamp=timestamp,
                raw_path=path,
                metadata=meta,
                source_label=source_label,
                method=method,
                processed_tsv=tsv,
                processed_image=_choose_newest(processed_images),
                topography_image=_choose_newest(topography_images),
                grid_x=max(1, grid_x),
                grid_y=max(1, grid_y),
                sampling_x_um=max(0.0, sampling_x),
                sampling_y_um=max(0.0, sampling_y),
                n_pixels=max(1, grid_x * grid_y),
                static_channels=list(header.get("static_channels", [])),
                dynamic_channels=list(header.get("dynamic_channels", [])),
                frequencies_hz=list(header.get("frequencies_hz", [])),
                warnings=item_warnings,
                processed_candidates=tsv_candidates,
            )
        )

    by_id: dict[str, list[ScanAcquisition]] = {}
    for item in acquisitions:
        by_id.setdefault(item.id, []).append(item)
    for identity, items in by_id.items():
        if len(items) < 2:
            continue
        warning = (f"Acquisition timestamp {items[0].timestamp} is shared by {len(items)} files; "
                   "each file is retained with a distinct source-path identity. Review duplicate copies before analysis.")
        warnings.append(warning)
        for item in items:
            relative = item.raw_path.resolve().relative_to(root).as_posix()
            item.id = f"{identity}_{hashlib.sha256(relative.encode()).hexdigest()[:12]}"
            item.warnings.append(warning)
    if len({item.id for item in acquisitions}) != len(acquisitions):
        raise ValueError("The same raw acquisition path was supplied more than once")

    grouped: dict[tuple[Any, ...], list[ScanAcquisition]] = {}
    for item in acquisitions:
        key = (
            item.source_label,
            item.method,
            round(item.sampling_x_um, 6),
            round(item.sampling_y_um, 6),
            item.grid_x,
            item.grid_y,
        )
        grouped.setdefault(key, []).append(item)

    collections: list[ScanCollection] = []
    for key, items in sorted(grouped.items(), key=lambda pair: str(pair[0])):
        source_label, method, sx, sy, grid_x, grid_y = key
        digest = hashlib.sha1(repr(key).encode()).hexdigest()[:8]
        collection_id = f"{_safe_id(str(source_label))}_{method}_{digest}"
        label = f"{DISPLAY_NAMES[method]} · {_sampling_label(float(sx), float(sy))} sampling"
        collection_warnings: list[str] = []
        nominal = _nominal_sampling(str(source_label))
        if nominal is not None and max(abs(nominal - float(sx)), abs(nominal - float(sy))) > max(0.25, nominal * 0.1):
            collection_warnings.append(
                f"Source label suggests {nominal:g} µm, but measured sampling is {_sampling_label(float(sx), float(sy))}."
            )
        collections.append(
            ScanCollection(
                id=collection_id,
                label=label,
                source_label=str(source_label),
                method=method,
                sampling_x_um=float(sx),
                sampling_y_um=float(sy),
                grid_x=int(grid_x),
                grid_y=int(grid_y),
                acquisitions=sorted(items, key=lambda item: (item.timestamp, str(item.raw_path))),
                warnings=collection_warnings,
            )
        )
    return ScanDiscovery(root=root, collections=collections, warnings=warnings)


def read_scan_pixels(acquisition: ScanAcquisition) -> ScanPixels:
    """Read one processed TSV as an oriented pixel grid with native sweeps."""
    if acquisition.processed_tsv is None:
        return _empty_pixels(acquisition)
    data = pd.read_csv(acquisition.processed_tsv, sep="\t", encoding="latin-1")
    if data.empty:
        return _empty_pixels(acquisition)

    x_raw = pd.to_numeric(data.get("X Position"), errors="coerce") if "X Position" in data else None
    y_raw = pd.to_numeric(data.get("Y Position"), errors="coerce") if "Y Position" in data else None
    if x_raw is not None and y_raw is not None and np.isfinite(x_raw).any() and np.isfinite(y_raw).any():
        x_um = np.asarray(x_raw, dtype=float) * 1e6
        y_um = np.asarray(y_raw, dtype=float) * 1e6
        x_values = _axis_centers(x_um[np.isfinite(x_um)], acquisition.grid_x)
        y_values = _axis_centers(y_um[np.isfinite(y_um)], acquisition.grid_y)[::-1]
        cols = np.array([int(np.argmin(np.abs(x_values - value))) for value in x_um], dtype=int)
        rows = np.array([int(np.argmin(np.abs(y_values - value))) for value in y_um], dtype=int)
    else:
        grid_x, grid_y = acquisition.grid_x, acquisition.grid_y
        rows = np.repeat(np.arange(grid_y), grid_x)[: len(data)]
        cols = np.tile(np.arange(grid_x), grid_y)[: len(data)]
        x_um, y_um = _local_grid(acquisition, len(data), rows, cols)

    position_index = (
        pd.to_numeric(data["Position Index"], errors="coerce").fillna(pd.Series(np.arange(len(data)))).astype(int).to_numpy()
        if "Position Index" in data else np.arange(len(data), dtype=int)
    )
    frame = pd.DataFrame({
        "row": rows,
        "column": cols,
        "curve_index": position_index,
        "local_x_um": x_um,
        "local_y_um": y_um,
    })
    static: dict[str, np.ndarray] = {}
    units: dict[str, str] = {}
    for raw, (quantity, unit) in STATIC_COLUMNS.items():
        if raw not in data:
            continue
        values = pd.to_numeric(data[raw], errors="coerce").to_numpy(dtype="float32")
        if quantity not in static or np.isfinite(values).sum() > np.isfinite(static[quantity]).sum():
            static[quantity] = values
            units[quantity] = unit

    dynamic: dict[float, dict[str, np.ndarray]] = {}
    for frequency_column in [name for name in data.columns if _base_name(name) == _FREQUENCY_BASE]:
        suffix = _SUFFIX.search(frequency_column)
        tag = suffix.group(0) if suffix else ""
        frequency_values = pd.to_numeric(data[frequency_column], errors="coerce").to_numpy(dtype=float)
        finite = frequency_values[np.isfinite(frequency_values)]
        if not finite.size:
            continue
        frequency = float(np.nanmedian(finite))
        bucket = dynamic.setdefault(frequency, {})
        for raw, (quantity, unit) in DYNAMIC_COLUMNS.items():
            column = f"{raw}{tag}"
            if column not in data:
                continue
            bucket[quantity] = pd.to_numeric(data[column], errors="coerce").to_numpy(dtype="float32")
            units[quantity] = unit
    return ScanPixels(frame=frame, static=static, dynamic=dynamic, units=units)


def local_to_stage(acquisition: ScanAcquisition, x_um: np.ndarray, y_um: np.ndarray) -> np.ndarray:
    """Apply JPK reflection/rotation and acquisition centre to local pixel centres."""
    meta = acquisition.metadata
    if not meta.has_position:
        return np.c_[x_um, y_um]
    theta = float(meta.scan_angle_rad or 0.0)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    reflected_x = (-1.0 if meta.reflect else 1.0) * np.asarray(x_um, dtype=float)
    local_y = np.asarray(y_um, dtype=float)
    return np.c_[
        cos_t * reflected_x - sin_t * local_y + float(meta.stage_x_um),
        sin_t * reflected_x + cos_t * local_y + float(meta.stage_y_um),
    ]


def scan_fingerprint(discovery: ScanDiscovery) -> str:
    digest = hashlib.sha256(CATALOG_VERSION.encode())
    for item in discovery.acquisitions:
        for path in (item.raw_path, item.processed_tsv, item.processed_image, item.topography_image):
            if path is None:
                digest.update(b"missing")
                continue
            stat = path.stat()
            digest.update(str(path.resolve()).encode())
            digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
            if stat.st_size <= 1 << 20:
                digest.update(path.read_bytes())
        digest.update(repr((item.metadata.stage_x_um, item.metadata.stage_y_um,
                            item.metadata.scan_w_um, item.metadata.scan_h_um,
                            item.metadata.scan_angle_rad, item.metadata.reflect)).encode())
    return digest.hexdigest()[:20]


def _processed_index(root: Path, *, include_all_tsv: bool = False) -> dict[str, dict[str, list[Path]]]:
    index: dict[str, dict[str, list[Path]]] = {
        "tsv": {}, "processed_image": {}, "topography_image": {},
    }
    for current, directories, filenames in os.walk(root):
        current_path = Path(current)
        directories[:] = sorted(
            name for name in directories
            if not name.startswith("._")
            and not name.lower().endswith((".zarr", ".qc"))
        )
        in_processed = any("processed" in part.lower() for part in current_path.relative_to(root).parts)
        for name in filenames:
            if name.startswith("._"):
                continue
            path = current_path / name
            timestamp = extract_timestamp(name)
            if not timestamp:
                continue
            lowered = name.lower()
            if lowered.endswith(".tsv") and (in_processed or include_all_tsv):
                index["tsv"].setdefault(timestamp, []).append(path)
            elif lowered.endswith(".jpk-qi-image"):
                kind = "processed_image" if in_processed else "topography_image"
                if not in_processed and not lowered.startswith("qi-fit-"):
                    continue
                index[kind].setdefault(timestamp, []).append(path)
    return index


def processed_tsv_issues(acquisitions: Iterable[ScanAcquisition]) -> list[str]:
    """Validate supplied measurements without treating a bad export as missing data."""
    issues = []
    for item in acquisitions:
        path = item.processed_tsv
        if path is None:
            issues.append(f"{item.raw_path.name}: no matching TSV in the selected folder")
            continue
        try:
            frame = pd.read_csv(path, sep="\t", encoding="latin-1")
            if len(frame) != item.n_pixels:
                raise ValueError(f"expected {item.n_pixels} rows, found {len(frame)}")
            if not item.static_channels and not (item.dynamic_channels and item.frequencies_hz):
                raise ValueError("no supported mechanical measurement columns with units")
            if "Position Index" in frame:
                indices = pd.to_numeric(frame["Position Index"], errors="coerce").to_numpy(dtype=float)
                if not np.array_equal(np.sort(indices), np.arange(item.n_pixels)):
                    raise ValueError("Position Index must identify each grid pixel exactly once")
            for axis in ("X Position", "Y Position"):
                if axis in frame and not np.isfinite(pd.to_numeric(frame[axis], errors="coerce")).all():
                    raise ValueError(f"{axis} contains invalid coordinates")
        except (ValueError, OSError, UnicodeError, pd.errors.ParserError) as exc:
            issues.append(f"{path.name}: {exc}")
    return issues


def _inspect_tsv(path: Path) -> dict[str, Any]:
    try:
        frame = pd.read_csv(path, sep="\t", encoding="latin-1")
    except Exception:
        return {}
    x = pd.to_numeric(frame.get("X Position"), errors="coerce") if "X Position" in frame else None
    y = pd.to_numeric(frame.get("Y Position"), errors="coerce") if "Y Position" in frame else None
    unique_x = np.unique(np.asarray(x.dropna(), dtype=float)) if x is not None else np.array([])
    unique_y = np.unique(np.asarray(y.dropna(), dtype=float)) if y is not None else np.array([])
    frequencies: list[float] = []
    for name in frame.columns:
        if _base_name(name) != _FREQUENCY_BASE:
            continue
        values = pd.to_numeric(frame[name], errors="coerce").dropna()
        if len(values):
            frequencies.append(float(values.median()))
    static = sorted({STATIC_COLUMNS[name][0] for name in frame.columns if name in STATIC_COLUMNS})
    dynamic = sorted({
        quantity
        for name in frame.columns
        for raw, (quantity, _unit) in DYNAMIC_COLUMNS.items()
        if _base_name(name) == raw
    })
    return {
        "grid_x": len(unique_x) or None,
        "grid_y": len(unique_y) or None,
        "sampling_x_um": _median_spacing(unique_x) * 1e6,
        "sampling_y_um": _median_spacing(unique_y) * 1e6,
        "static_channels": static,
        "dynamic_channels": dynamic,
        "frequencies_hz": sorted(set(frequencies)),
    }


def _median_spacing(values: np.ndarray) -> float:
    if len(values) < 2:
        return 0.0
    diffs = np.diff(np.sort(values.astype(float)))
    span = float(np.ptp(values.astype(float)))
    # Exported coordinates can split a nominal grid line by sub-picometres.
    # Those numerical crumbs must not become the measured sampling pitch.
    tolerance = max(abs(span) * 1e-6, 1e-15)
    finite = diffs[np.isfinite(diffs) & (np.abs(diffs) > tolerance)]
    return float(np.median(np.abs(finite))) if finite.size else 0.0


def _axis_centers(values: np.ndarray, expected: int) -> np.ndarray:
    """Collapse tiny floating-point coordinate splits to the instrument grid."""
    centers = np.unique(np.asarray(values, dtype=float))
    centers.sort()
    while len(centers) > max(1, expected):
        index = int(np.argmin(np.diff(centers)))
        merged = float((centers[index] + centers[index + 1]) / 2.0)
        centers = np.r_[centers[:index], merged, centers[index + 2:]]
    return centers


def _fallback_sampling(scan_size_um: Optional[float], grid: int) -> float:
    return float(scan_size_um) / grid if scan_size_um and grid else 0.0


def _source_label(root: Path, path: Path) -> str:
    relative = path.relative_to(root)
    return relative.parts[0] if len(relative.parts) > 1 else root.name


def _nominal_sampling(value: str) -> Optional[float]:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:u|µ)m", value, flags=re.IGNORECASE)
    return float(match.group(1)) if match else None


def _sampling_label(x: float, y: float) -> str:
    def number(value: float) -> str:
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{number(x)} µm" if abs(x - y) <= max(1e-6, max(x, y) * 0.01) else f"{number(x)} × {number(y)} µm"


def _processed_sort_key(path: Path) -> tuple[str, int, str]:
    matches = _PROCESSED_RUN.findall(str(path))
    run = matches[-1].replace("_", ".") if matches else ""
    try:
        modified = path.stat().st_mtime_ns
    except OSError:
        modified = 0
    return run, modified, str(path)


def _choose_processed(
    raw_path: Path,
    candidates: Iterable[Path],
    *,
    expected_rows: Optional[int] = None,
) -> Optional[Path]:
    candidates = [path for path in candidates if path and path.exists()]
    if not candidates:
        return None
    exact = [path for path in candidates if raw_path.stem in path.stem or raw_path.stem in str(path.parent)]
    pool = exact or candidates
    def score(path: Path) -> tuple[bool, str, int, str]:
        complete = expected_rows is None or _tsv_row_count(path) >= expected_rows
        run, modified, name = _processed_sort_key(path)
        return complete, run, modified, name

    return sorted(pool, key=score, reverse=True)[0]


def _tsv_row_count(path: Path) -> int:
    """Count TSV records cheaply without parsing its wide numeric columns."""
    try:
        with path.open("rb") as handle:
            lines = sum(1 for _line in handle)
        return max(0, lines - 1)
    except OSError:
        return 0


def _choose_newest(paths: Iterable[Path]) -> Optional[Path]:
    candidates = [path for path in paths if path.exists()]
    return sorted(candidates, key=_processed_sort_key, reverse=True)[0] if candidates else None


def _local_grid(acquisition: ScanAcquisition, count: int, rows: np.ndarray, cols: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    width = float(acquisition.metadata.scan_w_um or acquisition.sampling_x_um * acquisition.grid_x)
    height = float(acquisition.metadata.scan_h_um or acquisition.sampling_y_um * acquisition.grid_y)
    sx = width / max(1, acquisition.grid_x)
    sy = height / max(1, acquisition.grid_y)
    x = -width / 2 + (cols[:count] + 0.5) * sx
    y = height / 2 - (rows[:count] + 0.5) * sy
    return x, y


def _empty_pixels(acquisition: ScanAcquisition) -> ScanPixels:
    count = acquisition.grid_x * acquisition.grid_y
    rows = np.repeat(np.arange(acquisition.grid_y), acquisition.grid_x)
    cols = np.tile(np.arange(acquisition.grid_x), acquisition.grid_y)
    x, y = _local_grid(acquisition, count, rows, cols)
    return ScanPixels(
        frame=pd.DataFrame({
            "row": rows,
            "column": cols,
            "curve_index": np.arange(count, dtype=int),
            "local_x_um": x,
            "local_y_um": y,
        }),
        static={},
        dynamic={},
        units={},
    )
