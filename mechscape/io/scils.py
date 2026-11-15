"""SCiLS CSV spectra and coordinates, imported without changing normalization."""

from __future__ import annotations

import csv
import hashlib
import re
import shutil
import tempfile
from pathlib import Path
from typing import Callable

import dask.array as da
import numpy as np
import pandas as pd
import yaml
import zarr
from anndata import AnnData

from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.server.contracts import ModalityLayer, PluginDependency

PLUGIN_ID = "org.mechscape.scils"
PLUGIN_VERSION = "1.0.0"
BLOCK_SIZE = 64
MAX_CELLS = 50_000_000


def _reader(path: Path):
    """Read SCiLS metadata followed by a structured, delimited CSV table."""
    handle = path.open("r", encoding="utf-8-sig", newline="")
    metadata = {}
    try:
        for line in handle:
            if line.lstrip().startswith("#"):
                key, separator, value = line.lstrip()[1:].strip().partition(":")
                if separator:
                    metadata[key.strip()] = value.strip()
            elif line.strip():
                delimiter = ";" if ";" in line else "\t" if "\t" in line else ","
                header = next(csv.reader([line], delimiter=delimiter))
                return handle, metadata, [value.strip() for value in header], csv.reader(handle, delimiter=delimiter)
        raise ValueError(f"No CSV table in {path.name}")
    except Exception:
        handle.close()
        raise


def coordinate_exports(folder: Path) -> list[Path]:
    result = []
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or not path.is_file() or path.suffix.casefold() != ".csv":
            continue
        try:
            handle, _, header, _ = _reader(path)
            handle.close()
            if [value.casefold() for value in header] == ["spot index", "x", "y"]:
                result.append(path)
        except (OSError, ValueError, UnicodeError, csv.Error):
            continue
    return result


def source_files(source: str | Path) -> tuple[Path, Path, Path | None]:
    path = Path(source).expanduser().resolve()
    if path.is_dir():
        candidates = coordinate_exports(path)
        if len(candidates) != 1:
            raise ValueError("Choose one SCiLS coordinate CSV; this folder has zero or multiple regions")
        path = candidates[0]
    if not path.is_file() or path.suffix.casefold() != ".csv":
        raise ValueError("Choose a SCiLS coordinate CSV")
    # Each spectrum file must belong to this exact region, not the first CSV in a folder.
    candidates = []
    for candidate in sorted(path.parent.iterdir()):
        if not candidate.is_file() or candidate.suffix.casefold() != ".csv" or not candidate.stem.startswith(path.stem + "-"):
            continue
        handle, _, header, _ = _reader(candidate)
        handle.close()
        if header and header[0].casefold() == "m/z":
            candidates.append(candidate)
    if len(candidates) != 1:
        raise ValueError(f"{path.name} requires exactly one matching '{path.stem}-<normalization>.csv' spectrum export")
    companion = path.with_name(f"{path.stem}_Metabolomics_OmicsLayer.yaml")
    return path, candidates[0], companion if companion.is_file() else None


def _coordinates(path: Path):
    handle, metadata, header, rows = _reader(path)
    identifiers, points = [], []
    try:
        if [value.casefold() for value in header] != ["spot index", "x", "y"]:
            raise ValueError("SCiLS coordinates require Spot index;x;y columns")
        for line, row in enumerate(rows, 1):
            if not row:
                continue
            if len(row) != 3 or not re.fullmatch(r"\d+", row[0].strip()):
                raise ValueError(f"Invalid coordinate row {line}")
            identifiers.append(int(row[0]))
            points.append([float(row[1]), float(row[2])])
        if not identifiers or len(set(identifiers)) != len(identifiers):
            raise ValueError("SCiLS spot indices must be nonempty and unique")
        positions = np.asarray(points, dtype=float)
        if not np.isfinite(positions).all():
            raise ValueError("SCiLS coordinates must be finite")
        return identifiers, positions, metadata
    finally:
        handle.close()


def inspect_source(source: str | Path) -> dict:
    coordinates, spectra, companion = source_files(source)
    identifiers, _, coordinate_metadata = _coordinates(coordinates)
    handle, metadata, header, _ = _reader(spectra)
    handle.close()
    if not header or header[0].casefold() != "m/z":
        raise ValueError("SCiLS spectra require m/z followed by Spot <index> columns")
    spectrum_ids = []
    for value in header[1:]:
        match = re.fullmatch(r"Spot\s*(\d+)", value, re.I)
        if match is None:
            raise ValueError(f"Invalid spectrum spot column: {value!r}")
        spectrum_ids.append(int(match[1]))
    if len(set(spectrum_ids)) != len(spectrum_ids):
        raise ValueError("Duplicate spectrum spot columns")
    offsets = [offset for offset in (0, 1) if {value - offset for value in spectrum_ids} == set(identifiers)]
    if len(offsets) != 1:
        raise ValueError("Spectrum spot IDs do not match coordinate IDs with zero- or one-based indexing")
    for key in ("Object ID", "Generated from file"):
        if coordinate_metadata.get(key) and metadata.get(key) and coordinate_metadata[key] != metadata[key]:
            raise ValueError(f"SCiLS coordinate and spectrum exports disagree on {key}")
    unit = "source units"
    if companion:
        if companion.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("SCiLS companion metadata exceeds 16 MB")
        try:
            document = yaml.safe_load(companion.read_text(encoding="utf-8-sig"))
        except yaml.YAMLError as exc:
            raise ValueError("Invalid SCiLS companion YAML") from exc
        config = document.get("SpatialMetabolomics", {}) if isinstance(document, dict) else {}
        properties = config.get("niches_properties", {}) if isinstance(config, dict) else {}
        if not isinstance(properties, dict):
            raise ValueError("Invalid SCiLS niches_properties metadata")
        scale = properties.get("physical_scale")
        if scale is not None and not isinstance(scale, str):
            raise ValueError("SCiLS physical_scale must be a unit string")
        if scale in {"um", "\u00b5m", "micrometer", "micrometers"}:
            unit = "um"
    return {
        "source": str(coordinates), "coordinates": str(coordinates), "spectra": str(spectra),
        "companion": str(companion) if companion else None, "name": coordinates.stem,
        "n_spots": len(identifiers), "positioned_spots": len(identifiers),
        "coordinate_unit": unit, "calibrated": unit == "um", "spot_index_offset": offsets[0],
        "normalization": metadata.get("Normalization", "Unspecified"),
        "export_metadata": metadata, "coordinate_metadata": coordinate_metadata,
        "warnings": [] if unit == "um" else ["Coordinate units are not declared; physical-distance analyses are unavailable"],
    }


def import_source(store, source: str | Path, *, cancelled: Callable[[], bool] = lambda: False) -> ModalityLayer:
    inspection = inspect_source(source)
    coordinates = Path(inspection["coordinates"])
    digest = hashlib.blake2b(str(coordinates).encode(), digest_size=6).hexdigest()
    table_key = f"msi_{digest}"
    document = load_workspace(store.path)
    if any(layer.id == digest for layer in document.modality_layers) or table_key in store.sdata.tables:
        raise ValueError("This SCiLS region is already imported")
    identifiers, points, _ = _coordinates(coordinates)
    handle, _, header, rows = _reader(Path(inspection["spectra"]))
    source_indices = {int(re.fullmatch(r"Spot\s*(\d+)", value, re.I)[1]) - inspection["spot_index_offset"]: index for index, value in enumerate(header[1:])}
    order = np.array([source_indices[value] for value in identifiers])
    n_spots = len(identifiers)
    if n_spots > 100_000:
        handle.close()
        raise ValueError("SCiLS import supports up to 100,000 spots per region")
    mass_axis, total, detected = [], np.zeros(n_spots), np.zeros(n_spots, dtype=np.int64)
    try:
        with tempfile.TemporaryDirectory(prefix=".scils-", dir=store.path.parent) as temporary:
            array_path = Path(temporary) / "intensities.zarr"
            intensities = zarr.open_array(str(array_path), mode="w", shape=(n_spots, 0), chunks=(min(512, n_spots), BLOCK_SIZE), dtype="float64")
            block = np.empty((n_spots, BLOCK_SIZE), dtype=float)
            count = 0
            for line, row in enumerate(rows, 1):
                if cancelled():
                    raise InterruptedError("SCiLS import cancelled")
                if not row:
                    continue
                if len(row) != n_spots + 1:
                    raise ValueError(f"Spectrum row {line} has {len(row)} columns, expected {n_spots + 1}")
                mz = float(row[0])
                values = np.asarray(row[1:], dtype=float)[order]
                if not np.isfinite(mz) or mz <= 0 or not np.isfinite(values).all() or (values < 0).any():
                    raise ValueError(f"Spectrum row {line} requires positive m/z and finite, non-negative intensities")
                mass_axis.append(mz)
                if n_spots * len(mass_axis) > MAX_CELLS:
                    raise ValueError("SCiLS matrix exceeds the supported 50-million-value limit")
                block[:, count] = values
                total += values
                detected += values > 0
                count += 1
                if count == BLOCK_SIZE:
                    if shutil.disk_usage(store.path.parent).free < block.nbytes * 4:
                        raise OSError("Insufficient disk space for SCiLS import")
                    intensities.append(block, axis=1)
                    count = 0
            if not mass_axis or len(set(mass_axis)) != len(mass_axis):
                raise ValueError("SCiLS spectrum export requires nonempty, unique m/z values")
            if count:
                intensities.append(block[:, :count], axis=1)
            if cancelled():
                raise InterruptedError("SCiLS import cancelled")
            if shutil.disk_usage(store.path.parent).free < n_spots * len(mass_axis) * 8 + 16 * 1024 * 1024:
                raise OSError("Insufficient disk space to commit SCiLS matrix")
            adata = AnnData(X=da.from_zarr(str(array_path)),
                obs=pd.DataFrame({"spot_index": identifiers,
                    "spectrum_spot_index": np.array(identifiers) + inspection["spot_index_offset"],
                    "positioned": True, "total_intensity": total, "detected_features": detected},
                    index=[f"Spot {value}" for value in identifiers]),
                var=pd.DataFrame({"mz": mass_axis, "name": [f"m/z {value:.8g}" for value in mass_axis]},
                    index=[f"mz_{index}" for index in range(len(mass_axis))]))
            adata.obsm["spatial"] = points
            adata.uns["normalization"] = inspection["normalization"]
            adata.uns["mechscape_coordinate_unit"] = inspection["coordinate_unit"]
            store.put_modality_table(adata, name=table_key)
            # SpatialData currently loads tables eagerly on reopen. Cap matrix
            # size above and detach the temporary Dask graph before publishing.
            store.reload()
        layer = ModalityLayer(id=digest, modality="spatial_metabolomics", name=inspection["name"],
            element_keys=[table_key], coordinate_system=f"{table_key}_source", unit=inspection["coordinate_unit"],
            calibrated=inspection["calibrated"], source_reference=str(coordinates),
            plugin_id=PLUGIN_ID, plugin_version=PLUGIN_VERSION,
            metadata={**inspection, "n_features": len(mass_axis), "mz_min": min(mass_axis), "mz_max": max(mass_axis),
                "intensity_unit": f"{inspection['normalization']}-normalized intensity" if inspection["normalization"] != "Unspecified" else "intensity",
                "registration_pending": True})
        document.modality_layers.append(layer)
        if not any(item.id == PLUGIN_ID and item.version == PLUGIN_VERSION for item in document.plugin_dependencies):
            document.plugin_dependencies.append(PluginDependency(id=PLUGIN_ID, version=PLUGIN_VERSION, sha256=""))
        if cancelled():
            raise InterruptedError("SCiLS import cancelled")
        save_workspace(store.path, document)
        return layer
    except Exception:
        if table_key in store.sdata.tables:
            store.delete_element(table_key)
        raise
    finally:
        handle.close()


def spot_observations(store, layer, *, offset=0, limit=20000, frame="source") -> dict:
    from mechscape.io.spatial_transcriptomics import map_registration_points
    if layer.modality != "spatial_metabolomics" or not layer.element_keys:
        raise ValueError("Not a spatial metabolomics layer")
    adata = store.sdata.tables[layer.element_keys[0]]
    end = min(offset + limit, adata.n_obs)
    points = np.asarray(adata.obsm["spatial"][offset:end], dtype=float)
    if frame == "stage_um":
        transform = next((item for item in layer.transforms if item.id == layer.active_transform_id), None)
        if transform is None:
            raise ValueError("Commit and activate a registration before overlaying spots")
        points = map_registration_points(transform.model_dump(), points)
    elif frame != "source":
        raise ValueError("frame must be source or stage_um")
    return {"coordinate_system": "stage_um" if frame == "stage_um" else layer.coordinate_system,
        "unit": "um" if frame == "stage_um" else layer.unit, "total_spots": adata.n_obs,
        "positioned_spots": adata.n_obs, "offset": offset, "limit": limit,
        "spots": [{"barcode": str(adata.obs_names[index]), "x": float(point[0]), "y": float(point[1]),
            "total_intensity": float(adata.obs.iloc[index]["total_intensity"]),
            "detected_features": int(adata.obs.iloc[index]["detected_features"])}
            for index, point in enumerate(points, offset)]}


def ion_values(store, layer, query: str, *, tolerance_ppm: float = 10, limit: int = 20000) -> dict:
    if layer.modality != "spatial_metabolomics" or not layer.element_keys:
        raise ValueError("Not a spatial metabolomics layer")
    mz = float(query)
    if not np.isfinite(mz) or mz <= 0 or not np.isfinite(tolerance_ppm) or not 0 <= tolerance_ppm <= 1000:
        raise ValueError("m/z must be positive; tolerance must be 0..1000 ppm")
    adata = store.sdata.tables[layer.element_keys[0]]
    axis = adata.var["mz"].to_numpy(dtype=float)
    selected = np.abs(axis - mz) <= max(mz * tolerance_ppm / 1e6, np.finfo(float).eps * mz * 4)
    if not selected.any():
        raise LookupError(f"No exported m/z feature within {tolerance_ppm:g} ppm of {mz:g}")
    values = np.asarray(adata.X[:limit, selected]).sum(axis=1)
    points = np.asarray(adata.obsm["spatial"][:limit])
    return {"feature_id": f"mz:{mz:.12g}:{tolerance_ppm:g}", "feature_name": f"m/z {mz:.8g}",
        "unit": layer.metadata.get("intensity_unit", "intensity"), "total_spots": adata.n_obs,
        "mz": mz, "tolerance_ppm": tolerance_ppm, "matched_mz": axis[selected].tolist(),
        "spots": [{"barcode": str(adata.obs_names[index]), "x": float(point[0]), "y": float(point[1]), "value": float(values[index])}
            for index, point in enumerate(points)]}
