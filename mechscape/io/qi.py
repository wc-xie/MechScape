"""Discovery and compact image reading for high-resolution JPK QI ROIs."""

from __future__ import annotations

import hashlib
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional
from zipfile import ZipFile

import numpy as np

from mechscape.core.spatial import affine_2d
from mechscape.io.jpk import JpkFile, extract_timestamp, read_jpk_meta


_NORMALIZED_QI_FOLDER = "highresolutionqi"
_TOP_SUFFIXES = ("_trace", "_retrace")


def is_high_resolution_qi_folder(path_or_name: str | Path) -> bool:
    """Recognize the user-facing QI folder without depending on case/punctuation."""
    name = Path(path_or_name).name if isinstance(path_or_name, Path) else str(path_or_name)
    return re.sub(r"[^a-z0-9]", "", name.lower()) == _NORMALIZED_QI_FOLDER


def qi_folder_candidates(source: str | Path) -> list[Path]:
    """Return direct high-resolution QI children of an experiment folder."""
    root = Path(source)
    if not root.is_dir():
        return []
    return sorted(
        child.resolve()
        for child in root.iterdir()
        if child.is_dir() and not child.name.startswith("._") and is_high_resolution_qi_folder(child)
    )


def is_qi_acquisition_path(path: str | Path, explicit_folder: str | Path | None = None) -> bool:
    """True when an acquisition belongs to a recognized or selected QI subtree."""
    candidate = Path(path).resolve()
    if explicit_folder:
        folder = Path(explicit_folder).resolve()
        if candidate == folder or folder in candidate.parents:
            return True
    return any(is_high_resolution_qi_folder(parent) for parent in candidate.parents)


@dataclass
class QiRoiSource:
    id: str
    timestamp: str
    raw_path: Optional[Path] = None
    topography_path: Optional[Path] = None
    processed_path: Optional[Path] = None
    metadata: Optional[JpkFile] = None
    label: str = "Unlabelled"
    source_label: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def positioned(self) -> bool:
        return bool(self.metadata and self.metadata.has_position)

    @property
    def processed(self) -> bool:
        return self.processed_path is not None

    def to_inspection(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "positioned": self.positioned,
            "processed": self.processed,
            "has_topography": self.topography_path is not None or self.raw_path is not None,
            "label": self.label,
            "source_label": self.source_label,
            "warnings": list(self.warnings),
        }


@dataclass
class QiDiscovery:
    folder: Path
    rois: list[QiRoiSource]
    warnings: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {
            "n_qi_rois": len(self.rois),
            "n_qi_positioned": sum(roi.positioned for roi in self.rois),
            "n_qi_processed": sum(roi.processed for roi in self.rois),
            "n_qi_unplaced": sum(not roi.positioned for roi in self.rois),
        }


def discover_qi_rois(folder: str | Path) -> QiDiscovery:
    """Pair QI raw, topography and processed images by exact acquisition timestamp."""
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"High-resolution QI folder does not exist: {root}")

    raw: dict[str, list[Path]] = {}
    topography: dict[str, list[Path]] = {}
    processed: dict[str, list[Path]] = {}
    for current, directories, filenames in os.walk(root):
        current_path = Path(current)
        in_processed = any("processed" in part.lower() for part in current_path.relative_to(root).parts)
        directories[:] = sorted(
            name for name in directories
            if not name.startswith(".")
            and not name.startswith("._")
            and not name.startswith("_")
            and not name.lower().endswith((".zarr", ".qc"))
        )
        for name in filenames:
            if name.startswith("._"):
                continue
            path = current_path / name
            timestamp = extract_timestamp(name)
            if not timestamp:
                continue
            lowered = name.lower()
            if lowered.endswith(".jpk-qi-data") and not in_processed:
                raw.setdefault(timestamp, []).append(path)
            elif lowered.endswith(".jpk-qi-image"):
                if in_processed:
                    processed.setdefault(timestamp, []).append(path)
                elif lowered.startswith("qi-fit-"):
                    topography.setdefault(timestamp, []).append(path)

    warnings: list[str] = []
    rois: list[QiRoiSource] = []
    for timestamp in sorted(set(raw) | set(topography) | set(processed)):
        raw_path = _choose_shallowest(root, raw.get(timestamp, []), "raw QI", warnings)
        top_path = _choose_shallowest(root, topography.get(timestamp, []), "QI topography", warnings)
        processed_path = _choose_processed(processed.get(timestamp, []), warnings)
        metadata = read_jpk_meta(raw_path) if raw_path else None
        source_label = _processed_source_label(root, processed_path) if processed_path else ""
        label = _display_label(source_label) if source_label else (
            "Unplaced" if not (metadata and metadata.has_position) else "Unlabelled"
        )
        roi_warnings: list[str] = []
        if not raw_path:
            roi_warnings.append("No matching raw QI acquisition; spatial position is unavailable.")
        elif not metadata or not metadata.has_position:
            roi_warnings.append("Raw QI acquisition has no usable sample-surface position.")
        if not processed_path:
            roi_warnings.append("No processed mechanical QI image; topography channels only.")
        if not top_path and not raw_path:
            roi_warnings.append("No topography image is available.")
        rois.append(
            QiRoiSource(
                id=_roi_id(timestamp),
                timestamp=timestamp,
                raw_path=raw_path,
                topography_path=top_path,
                processed_path=processed_path,
                metadata=metadata,
                label=label,
                source_label=source_label,
                warnings=roi_warnings,
            )
        )
    return QiDiscovery(root, rois, warnings)


def _choose_shallowest(
    root: Path, paths: Iterable[Path], kind: str, warnings: list[str]
) -> Optional[Path]:
    candidates = sorted(paths, key=lambda path: (len(path.relative_to(root).parts), str(path)))
    if len(candidates) > 1:
        warnings.append(
            f"Several {kind} files share timestamp {extract_timestamp(candidates[0].name)}; "
            f"using {candidates[0].name}."
        )
    return candidates[0] if candidates else None


def _choose_processed(paths: Iterable[Path], warnings: list[str]) -> Optional[Path]:
    candidates = list(paths)
    if not candidates:
        return None
    # Prefer the newest processing-run timestamp, then mtime and path for a
    # deterministic choice when a run was copied or duplicated.
    candidates.sort(
        key=lambda path: (_processed_run_timestamp(path), path.stat().st_mtime_ns, str(path)),
        reverse=True,
    )
    if len(candidates) > 1:
        warnings.append(
            f"Several processed QI images share timestamp {extract_timestamp(candidates[0].name)}; "
            f"using the newest processing run."
        )
    return candidates[0]


def _processed_run_timestamp(path: Path) -> str:
    matches = re.findall(
        r"processed[-_](\d{4}[._-]\d{2}[._-]\d{2}[-_](?:\d{2}[._:]){2}\d{2}(?:[._]\d+)?)",
        str(path),
        flags=re.IGNORECASE,
    )
    return matches[-1].replace("_", ".") if matches else ""


def _processed_source_label(root: Path, path: Path) -> str:
    for parent in path.parents:
        if parent == root:
            break
        if "processed" in parent.name.lower():
            relative = path.relative_to(parent)
            first = relative.parts[0] if relative.parts else ""
            if first and "processed" not in first.lower() and not first.lower().startswith("qi-data-"):
                return first
            continue
    return ""


def _display_label(source: str) -> str:
    if source.strip().lower() == "magrin":
        return "Margin"
    return source.strip() or "Unlabelled"


def _roi_id(timestamp: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z]", "", timestamp)
    return f"qi_{safe}" if safe else f"qi_{hashlib.sha1(timestamp.encode()).hexdigest()[:12]}"


CHANNELS: dict[str, dict[str, str]] = {
    "v_deflection": {"label": "Vertical deflection", "unit": "N"},
    "measured_height": {"label": "Measured height", "unit": "nm"},
    "slope": {"label": "Slope", "unit": ""},
    "adhesion_preview": {"label": "Adhesion (preview)", "unit": "N"},
    "height": {"label": "Height", "unit": "nm"},
    "baseline": {"label": "Baseline", "unit": "N"},
    "minimum_force": {"label": "Minimum force", "unit": "N"},
    "baseline_offset": {"label": "Baseline offset", "unit": "N"},
    "dissipation": {"label": "Dissipation", "unit": "J"},
    "contact_point": {"label": "Contact point", "unit": "m"},
    "young_modulus": {"label": "Young's modulus", "unit": "Pa"},
    "x_location": {"label": "X location", "unit": "m"},
    "contact_point_offset": {"label": "Contact point offset", "unit": "m"},
    "residual_rms": {"label": "Residual RMS", "unit": "N"},
    "adhesion": {"label": "Adhesion", "unit": "N"},
}


@dataclass
class QiImageData:
    data: np.ndarray  # c, y, x
    channels: list[dict[str, Any]]


def read_qi_image(path: str | Path, *, source: str) -> QiImageData:
    """Read a compact JPK QI TIFF and return scaled, vertically oriented float data."""
    from mechscape._paths import ensure_tools_on_path

    ensure_tools_on_path()
    from jpkreader import loadfile

    item = loadfile(str(path))
    arrays: list[np.ndarray] = []
    channels: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_name, values in item.imagedata.items():
        canonical = canonical_qi_channel(raw_name, source)
        if canonical in seen:
            canonical = f"{canonical}_{len(seen) + 1}"
        seen.add(canonical)
        meta = dict(CHANNELS.get(canonical, {"label": _humanize(canonical), "unit": ""}))
        meta.update({"name": canonical, "raw_name": str(raw_name), "source": source})
        arrays.append(np.asarray(values, dtype="float32"))
        channels.append(meta)
    if not arrays:
        raise ValueError(f"No readable QI image channels in {Path(path).name}")
    shape = arrays[0].shape
    if any(array.shape != shape for array in arrays):
        raise ValueError(f"QI channels have inconsistent dimensions in {Path(path).name}")
    return QiImageData(np.stack(arrays), channels)


def read_embedded_qi_image(raw_path: str | Path) -> QiImageData:
    """Read only the small embedded preview TIFF from a raw QI ZIP archive."""
    raw = Path(raw_path)
    with ZipFile(raw) as archive:
        try:
            payload = archive.read("data-image.jpk-qi-image")
        except KeyError as exc:
            raise ValueError(f"{raw.name} has no embedded QI image") from exc
    with tempfile.NamedTemporaryFile(suffix=".jpk-qi-image") as handle:
        handle.write(payload)
        handle.flush()
        return read_qi_image(handle.name, source="topography")


def canonical_qi_channel(raw_name: str, source: str) -> str:
    name = str(raw_name).strip()
    name = re.sub(r"^\d+-", "", name)
    for suffix in _TOP_SUFFIXES:
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    aliases = {
        "vdeflection": "v_deflection",
        "measuredheight": "measured_height",
        "minimum": "minimum_force",
        "young_modulus": "young_modulus",
        "residual_rms": "residual_rms",
    }
    key = aliases.get(key, key)
    if key == "adhesion" and source == "topography":
        return "adhesion_preview"
    return key


def _humanize(value: str) -> str:
    return value.replace("_", " ").strip().title()


def qi_pixel_to_stage(
    meta: JpkFile,
    width: int,
    height: int,
    *,
    center_um: Optional[tuple[float, float]] = None,
):
    """Map the vertically oriented QI array's pixel edges into sample-surface µm."""
    if center_um is None and meta.has_position:
        center_um = (float(meta.stage_x_um), float(meta.stage_y_um))
    if center_um is None or not meta.scan_w_um or not meta.scan_h_um:
        raise ValueError("QI placement needs position and scan dimensions")
    sx = float(meta.scan_w_um) / width
    sy = float(meta.scan_h_um) / height
    theta = float(meta.scan_angle_rad or 0.0)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    reflect = -1.0 if meta.reflect else 1.0
    local = np.array(
        [
            [reflect * sx, 0.0, -reflect * float(meta.scan_w_um) / 2.0],
            [0.0, -sy, float(meta.scan_h_um) / 2.0],
            [0.0, 0.0, 1.0],
        ]
    )
    rotate_translate = np.array(
        [
            [cos_t, -sin_t, float(center_um[0])],
            [sin_t, cos_t, float(center_um[1])],
            [0.0, 0.0, 1.0],
        ]
    )
    return affine_2d(rotate_translate @ local)


def lightweight_qi_fingerprint(discovery: QiDiscovery) -> str:
    """Fingerprint QI inputs without streaming the large raw archives."""
    digest = hashlib.sha256()
    for roi in discovery.rois:
        digest.update(roi.id.encode())
        for path in (roi.raw_path, roi.topography_path, roi.processed_path):
            if path is None:
                digest.update(b"missing")
                continue
            stat = path.stat()
            digest.update(str(path.resolve()).encode())
            digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
            if stat.st_size <= 2 << 20:
                digest.update(path.read_bytes())
            elif path.suffix.lower() == ".jpk-qi-data":
                # Discovery already normalized the global header.  Hash that
                # compact metadata instead of reopening the raw archive's
                # 16k-entry ZIP central directory over SMB.
                meta = roi.metadata
                if meta is not None:
                    digest.update(
                        repr(
                            (
                                meta.stage_x_um,
                                meta.stage_y_um,
                                meta.legacy_stage_x_um,
                                meta.legacy_stage_y_um,
                                meta.scan_w_um,
                                meta.scan_h_um,
                                meta.grid_x,
                                meta.grid_y,
                                meta.scan_angle_rad,
                                meta.reflect,
                            )
                        ).encode()
                    )
    return digest.hexdigest()[:16]


def image_corners(transform, width: int, height: int) -> list[list[float]]:
    """Return deck.gl corner order: left-bottom, left-top, right-top, right-bottom."""
    matrix = transform.to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
    pixels = np.array([[0, height], [0, 0], [width, 0], [width, height]], dtype=float)
    mapped = (np.asarray(matrix) @ np.c_[pixels, np.ones(4)].T).T[:, :2]
    return [[float(x), float(y)] for x, y in mapped]
