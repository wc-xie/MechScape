"""
Reader for JPK force-map / QI files.

Wraps ``tools/mechscape._backends.jpkreader`` (``loadfile``) for metadata and enumerates the niche
files + their ``mechscape._backends.afm_microrheology`` ``*_processed/*.tsv`` outputs.  Ports the
still-useful helpers from ``tools/Mechanomics_layer_generator.py`` as typed
functions (no ``"unknown"`` string sentinels).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional
from zipfile import ZipFile


JpkKind = Literal["force-map", "qi-data", "qi-image", "unknown"]
_JPK_GLOBS = ("*.jpk-qi-data", "*.jpk-force-map", "*.jpk-qi-image")
_ARCHIVE_DIR_NAMES = {"raw_instrument_bundle"}

_TS_PATTERNS = (
    (re.compile(r"(\d{4}\.\d{2}\.\d{2})-(\d{2}\.\d{2}\.\d{2}\.?\d*)"), ".", ".", "."),
    (re.compile(r"(\d{4}_\d{2}_\d{2})-(\d{2}_\d{2}_\d{2})"), "_", "_", None),
    (re.compile(r"(\d{4}-\d{2}-\d{2})T?(\d{2}:\d{2}:\d{2})"), "-", ":", None),
)


def kind_of(name: str) -> JpkKind:
    n = name.lower()
    for suffix, kind in (
        (".jpk-qi-data", "qi-data"),
        (".jpk-force-map", "force-map"),
        (".jpk-qi-image", "qi-image"),
    ):
        if n.endswith(suffix):
            return kind  # type: ignore[return-value]
    return "unknown"


def extract_timestamp(name: str) -> str:
    """ISO-ish timestamp from a JPK filename; ``''`` if none found."""
    for pat, dsep, tsep, mssep in _TS_PATTERNS:
        m = pat.search(name)
        if not m:
            continue
        date = m.group(1).replace(dsep, "-")
        time = m.group(2).replace(tsep, ":")
        parts = time.split(":")
        if mssep and len(parts) == 4:
            time = f"{parts[0]}:{parts[1]}:{parts[2]}.{parts[3]}"
        return f"{date}T{time}"
    return ""


@dataclass
class JpkFile:
    """JPK file metadata in the shared sample-surface coordinate frame.

    ``stage_x_um`` and ``stage_y_um`` retain their historical public names,
    but contain the force-map centre expressed relative to the sample surface.
    """

    path: Path
    kind: JpkKind
    timestamp: str
    stage_x_um: Optional[float]
    stage_y_um: Optional[float]
    scan_w_um: Optional[float]
    scan_h_um: Optional[float]
    grid_x: Optional[int]
    grid_y: Optional[int]
    scan_angle_rad: Optional[float] = None
    reflect: bool = False
    # Older MechScape projects and their tissue mosaics used the JPK
    # instrument/world convention (motor-stage + tip-scanner-base).  Retain
    # that centre as an explicit compatibility coordinate so optional QI can
    # be placed into an existing legacy project without a large frame offset.
    legacy_stage_x_um: Optional[float] = None
    legacy_stage_y_um: Optional[float] = None

    @property
    def has_position(self) -> bool:
        return self.stage_x_um is not None and self.stage_y_um is not None

    @property
    def surface_x_um(self) -> Optional[float]:
        return self.stage_x_um

    @property
    def surface_y_um(self) -> Optional[float]:
        return self.stage_y_um

    @property
    def coordinate_frame(self) -> str:
        return "sample-surface"


def enumerate_jpk_files(base_dir: str | Path) -> list[Path]:
    """Recursively enumerate acquisitions, excluding generated/metadata files.

    Processing pipelines can write ``.jpk-qi-image`` previews below folders
    whose names contain ``processed``.  Those files are derived output, not
    independent acquisition sites, and must not be re-imported on a recursive
    project scan.  ``raw_instrument_bundle`` is an archival copy used to retain
    the original instrument export beside normalized top-level acquisitions;
    importing both copies would duplicate every measurement site.
    """
    base = Path(base_dir)
    suffixes = tuple(pattern[1:] for pattern in _JPK_GLOBS)
    out: list[Path] = []
    for root, directories, filenames in os.walk(base):
        # Prune before descent: network-hosted Zarr/processed trees can contain
        # thousands of files even though none are independent acquisitions.
        directories[:] = sorted(
            name
            for name in directories
            if not _excluded_scan_directory(name)
        )
        root_path = Path(root)
        for name in filenames:
            lowered = name.lower()
            if name.startswith("._") or lowered.startswith("qi-fit-"):
                continue
            if lowered.endswith(suffixes):
                out.append(root_path / name)
    return _deduplicate_acquisitions(base, out)


def _excluded_scan_directory(name: str) -> bool:
    lowered = name.lower()
    return (
        name.startswith("._")
        or "processed" in lowered
        or lowered in _ARCHIVE_DIR_NAMES
        or lowered.endswith(".mscape.zarr")
        or lowered.endswith(".mscape.qc")
    )


def _deduplicate_acquisitions(base: Path, paths: list[Path]) -> list[Path]:
    """Collapse copied acquisitions while preferring the shallow normalized path."""
    ordered = sorted(paths, key=lambda path: (len(path.relative_to(base).parts), str(path)))
    seen: set[tuple[str, int, int]] = set()
    unique: list[Path] = []
    for path in ordered:
        stat = path.stat()
        identity = (path.name, stat.st_size, stat.st_mtime_ns)
        if identity in seen:
            continue
        seen.add(identity)
        unique.append(path)
    return sorted(unique)


def read_jpk_meta(path: str | Path) -> JpkFile:

    path = Path(path)
    kind = kind_of(path.name)
    raw_header: dict[str, str] = {}
    try:
        if kind in ("force-map", "qi-data"):
            # Layer construction needs only the two global property files.  The
            # general-purpose reader also scans and parses every curve segment
            # (and image data), which can turn a metadata lookup on a multi-GB
            # QI archive over SMB into a many-minute operation.
            from mechscape._backends.jpkreader.jpk.parsejpkheader import parseJPKheader

            with ZipFile(path) as archive:
                header = _properties(archive.read("header.properties"))
                raw_header = header
                if kind == "qi-data":
                    return _qi_file_from_header(path, header)
                shared = _properties(archive.read("shared-data/header.properties"))
            md = parseJPKheader(str(path), header, shared, path.suffix.lstrip("."))
        else:
            from mechscape._backends.jpkreader import loadfile

            md = loadfile(str(path)).filemetadata
    except Exception:
        md = {}
    common = md.get("common", {}) if isinstance(md, dict) else {}

    # ``stage_position`` is a compatibility alias used by older tools.  New
    # readers prefer the explicit sample-surface key.
    stage = common.get("surface_position") or common.get("stage_position") or {}
    scan = common.get("scan_size", {}) or {}
    grid = common.get("grid_pixels", {}) or {}

    def _um_from_mm(v):
        return float(v) * 1000.0 if isinstance(v, (int, float)) else None

    def _um_from_nm(v):
        return float(v) / 1000.0 if isinstance(v, (int, float)) else None

    def _suffix_value(suffix: str) -> Optional[str]:
        return next((value for key, value in raw_header.items() if key.endswith(suffix)), None)

    angle_value = _suffix_value("position-pattern.grid.theta")
    reflect_value = _suffix_value("position-pattern.grid.reflect")
    legacy_stage_x_um, legacy_stage_y_um = _legacy_stage_position_um(raw_header)

    return JpkFile(
        path=path,
        kind=kind,
        timestamp=extract_timestamp(path.name),
        stage_x_um=_um_from_mm(stage.get("x_mm")),
        stage_y_um=_um_from_mm(stage.get("y_mm")),
        scan_w_um=_um_from_nm(scan.get("x_nm")),
        scan_h_um=_um_from_nm(scan.get("y_nm")),
        grid_x=int(grid["x"]) if isinstance(grid.get("x"), (int, float)) else None,
        grid_y=int(grid["y"]) if isinstance(grid.get("y"), (int, float)) else None,
        scan_angle_rad=float(angle_value) if angle_value is not None else None,
        reflect=str(reflect_value).lower() == "true",
        legacy_stage_x_um=legacy_stage_x_um,
        legacy_stage_y_um=legacy_stage_y_um,
    )


def _legacy_stage_position_um(properties: dict[str, str]) -> tuple[Optional[float], Optional[float]]:
    """Return the centre convention used by migrated MechScape projects.

    Legacy layer files placed map centres at the motor-stage translation plus
    the tip-scanner-base translation, without applying the grid-centre term.
    Keeping this compatibility calculation beside the canonical
    sample-surface position makes the selected project frame explicit.
    """

    def value(suffix: str) -> Optional[float]:
        raw = next((v for key, v in properties.items() if key.endswith(suffix)), None)
        try:
            return float(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    motor_x = value("motor-stage-moved.parameters.transform.translatex")
    motor_y = value("motor-stage-moved.parameters.transform.translatey")
    tip_x = value("tip-scanner-base.parameters.transform.translatex")
    tip_y = value("tip-scanner-base.parameters.transform.translatey")
    if None in (motor_x, motor_y, tip_x, tip_y):
        return None, None
    return (motor_x + tip_x) * 1e6, (motor_y + tip_y) * 1e6


def _qi_file_from_header(path: Path, properties: dict[str, str]) -> JpkFile:
    """Parse placement-only QI metadata without expanding the full JPK tree."""

    def number(suffix: str) -> Optional[float]:
        raw = next((v for key, v in properties.items() if key.endswith(suffix)), None)
        try:
            return float(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    surface = _surface_position_um(properties)
    legacy = _legacy_stage_position_um(properties)
    width_m = number("position-pattern.grid.ulength")
    height_m = number("position-pattern.grid.vlength")
    grid_x = number("position-pattern.grid.ilength")
    grid_y = number("position-pattern.grid.jlength")
    angle = number("position-pattern.grid.theta")
    reflect = next(
        (value for key, value in properties.items() if key.endswith("position-pattern.grid.reflect")),
        "false",
    )
    return JpkFile(
        path=path,
        kind="qi-data",
        timestamp=extract_timestamp(path.name),
        stage_x_um=surface[0],
        stage_y_um=surface[1],
        scan_w_um=width_m * 1e6 if width_m is not None else None,
        scan_h_um=height_m * 1e6 if height_m is not None else None,
        grid_x=int(grid_x) if grid_x is not None else None,
        grid_y=int(grid_y) if grid_y is not None else None,
        scan_angle_rad=angle,
        reflect=str(reflect).lower() == "true",
        legacy_stage_x_um=legacy[0],
        legacy_stage_y_um=legacy[1],
    )


def _surface_position_um(properties: dict[str, str]) -> tuple[Optional[float], Optional[float]]:
    """Compose the flat JPK coordinate tree and return a sample-surface centre."""

    def raw(suffix: str, default: Optional[float] = None) -> Optional[float]:
        value = next((v for key, v in properties.items() if key.endswith(suffix)), None)
        try:
            return float(value) if value is not None else default
        except (TypeError, ValueError):
            return default

    def text(suffix: str) -> Optional[str]:
        return next((v for key, v in properties.items() if key.endswith(suffix)), None)

    def matmul(left, right):
        return (
            (
                left[0][0] * right[0][0] + left[0][1] * right[1][0],
                left[0][0] * right[0][1] + left[0][1] * right[1][1],
            ),
            (
                left[1][0] * right[0][0] + left[1][1] * right[1][0],
                left[1][0] * right[0][1] + left[1][1] * right[1][1],
            ),
        )

    def matvec(matrix, vector):
        return (
            matrix[0][0] * vector[0] + matrix[0][1] * vector[1],
            matrix[1][0] * vector[0] + matrix[1][1] * vector[1],
        )

    def to_world(start: str):
        matrix = ((1.0, 0.0), (0.0, 1.0))
        translation = (0.0, 0.0)
        current = start
        visited: set[str] = set()
        while current != "world":
            if current in visited:
                return None
            visited.add(current)
            base = f"coordinate-system-map.{current}."
            reference = text(base + "reference-identifier.name")
            if not reference:
                return None
            node_matrix = (
                (raw(base + "parameters.transform.scalex", 1.0), raw(base + "parameters.transform.shearx", 0.0)),
                (raw(base + "parameters.transform.sheary", 0.0), raw(base + "parameters.transform.scaley", 1.0)),
            )
            if any(value is None for row in node_matrix for value in row):
                return None
            node_translation = (
                raw(base + "parameters.transform.translatex", 0.0),
                raw(base + "parameters.transform.translatey", 0.0),
            )
            if None in node_translation:
                return None
            transformed = matvec(node_matrix, translation)
            translation = (transformed[0] + node_translation[0], transformed[1] + node_translation[1])
            matrix = matmul(node_matrix, matrix)
            current = reference
        return matrix, translation

    tip = to_world("tip-scanner-base")
    surface = to_world("surface")
    if tip is None or surface is None:
        return None, None
    grid = (raw("position-pattern.grid.xcenter", 0.0), raw("position-pattern.grid.ycenter", 0.0))
    if None in grid:
        return None, None
    tip_point = matvec(tip[0], grid)
    tip_world = (tip_point[0] + tip[1][0], tip_point[1] + tip[1][1])
    matrix, translation = surface
    dx, dy = tip_world[0] - translation[0], tip_world[1] - translation[1]
    det = matrix[0][0] * matrix[1][1] - matrix[0][1] * matrix[1][0]
    if abs(det) < 1e-15:
        return None, None
    local = (
        (matrix[1][1] * dx - matrix[0][1] * dy) / det,
        (-matrix[1][0] * dx + matrix[0][0] * dy) / det,
    )
    return local[0] * 1e6, local[1] * 1e6


def _properties(payload: bytes) -> dict[str, str]:
    """Parse the simple ``key=value`` property files stored in JPK archives."""
    properties: dict[str, str] = {}
    for line in payload.decode("utf-8", errors="replace").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        properties[key] = value
    return properties


def find_processed_dir(base_dir: str | Path) -> Optional[Path]:
    """The ``*_processed*`` folder holding per-niche TSV output, if present."""
    base = Path(base_dir)
    for child in sorted(base.iterdir()):
        if child.is_dir() and "processed" in child.name.lower():
            return child
    return None


def find_processed_tsv(
    jpk_path: str | Path, processed_dir: str | Path | None
) -> Optional[Path]:
    """Locate the ``mechscape._backends.afm_microrheology`` TSV for one niche's JPK file."""
    jpk_path = Path(jpk_path)
    roots: list[Path] = []
    if processed_dir is not None:
        roots.append(Path(processed_dir))

    # A project can contain several acquisition groups, each with its own
    # ``*_processed-*`` sibling (for example force maps plus high-resolution
    # QI).  Prefer the configured root, then fall back to the acquisition's
    # nearest processing root.
    local_root = find_processed_dir(jpk_path.parent)
    if local_root is not None and local_root not in roots:
        roots.append(local_root)

    stem = jpk_path.stem
    for root in roots:
        for sub in sorted(root.glob(f"{stem}*")):
            if sub.is_dir():
                tsvs = sorted(sub.glob("*.tsv"))
                if tsvs:
                    return tsvs[0]
            elif sub.suffix == ".tsv":
                return sub
        direct = sorted(root.glob(f"{stem}*.tsv"))
        if direct:
            return direct[0]
    return None
