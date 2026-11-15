"""Reference 10x-style spatial transcriptomics importer.

Counts remain sparse; source pixel coordinates are never silently interpreted
as stage micrometres. This is bundled MechScape code, not a third-party plugin.
"""

from __future__ import annotations

import csv
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import h5py
import numpy as np
from anndata import AnnData
from scipy import sparse

from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.science.registration.landmark import fit_affine
from mechscape.models.project import ModalityLayer, ModalityTransform, PluginDependency


PLUGIN_ID = "org.mechscape.spatialtranscriptomics"
PLUGIN_VERSION = "1.0.0"


def _sources(source: str | Path) -> tuple[Path, Path, Path | None]:
    path = Path(source).expanduser().resolve()
    folder = path if path.is_dir() else path.parent
    matrix = path if path.is_file() and path.name.endswith(".h5") else folder / "filtered_feature_bc_matrix.h5"
    projection = folder / "Spatial-Projection.csv"
    if not matrix.is_file() or not projection.is_file():
        raise ValueError("Spatial transcriptomics requires filtered_feature_bc_matrix.h5 and Spatial-Projection.csv")
    images = [item for item in folder.glob("*.png") if not item.name.startswith("._")]
    image = images[0] if images else None
    return matrix, projection, image


def inspect_source(source: str | Path) -> dict[str, Any]:
    matrix, projection, image = _sources(source)
    with h5py.File(matrix, "r") as handle:
        group = handle.get("matrix")
        if group is None or not all(key in group for key in ("data", "indices", "indptr", "shape", "barcodes", "features")):
            raise ValueError("unsupported 10x matrix layout")
        shape = tuple(int(value) for value in group["shape"][:])
        if len(shape) != 2 or len(group["barcodes"]) != shape[1] or len(group["indptr"]) != shape[1] + 1:
            raise ValueError("matrix dimensions and barcodes disagree")
        genes = shape[0]
        spots = shape[1]
        barcodes = {value.decode("utf-8") for value in group["barcodes"][:]}
    matched = 0
    with projection.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"Barcode", "X Coordinate", "Y Coordinate"}.issubset(reader.fieldnames or []):
            raise ValueError("projection CSV needs Barcode, X Coordinate, and Y Coordinate columns")
        matched = sum(1 for row in reader if row["Barcode"] in barcodes)
    return {
        "source": str(matrix.parent), "matrix": str(matrix), "projection": str(projection),
        "reference_image": str(image) if image else None,
        "n_spots": spots, "n_genes": genes, "positioned_spots": matched,
        "calibrated": False, "coordinate_unit": "source pixels",
        "warnings": [] if matched == spots else [f"{spots - matched} barcodes lack projection coordinates"],
    }


def import_source(store, source: str | Path, *, cancelled: Callable[[], bool] = lambda: False) -> ModalityLayer:
    inspection = inspect_source(source)
    matrix_path = Path(inspection["matrix"])
    projection_path = Path(inspection["projection"])
    digest = hashlib.blake2b(str(matrix_path).encode(), digest_size=6).hexdigest()
    table_key = f"st_{digest}"
    document = load_workspace(store.path)
    if any(item.id == digest for item in document.modality_layers) or table_key in store.sdata.tables:
        raise ValueError("this spatial transcriptomics matrix is already imported")
    if cancelled():
        raise RuntimeError("import cancelled")
    with h5py.File(matrix_path, "r") as handle:
        matrix = handle["matrix"]
        shape = tuple(int(value) for value in matrix["shape"][:])
        counts = sparse.csc_matrix(
            (matrix["data"][:], matrix["indices"][:], matrix["indptr"][:]), shape=shape
        ).T.tocsr()
        barcodes = [value.decode("utf-8") for value in matrix["barcodes"][:]]
        feature_ids = [value.decode("utf-8") for value in matrix["features"]["id"][:]]
        feature_names = [value.decode("utf-8") for value in matrix["features"]["name"][:]]
    if cancelled():
        raise RuntimeError("import cancelled")
    coordinates: dict[str, tuple[float, float]] = {}
    with projection_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            coordinates[row["Barcode"]] = (float(row["X Coordinate"]), float(row["Y Coordinate"]))
    spatial = np.asarray([coordinates.get(item, (np.nan, np.nan)) for item in barcodes], dtype="float64")
    adata = AnnData(X=counts)
    adata.obs_names = barcodes
    adata.var_names = feature_ids
    adata.var["name"] = feature_names
    adata.obsm["spatial"] = spatial
    adata.obs["positioned"] = np.isfinite(spatial).all(axis=1)
    adata.obs["total_counts"] = np.asarray(counts.sum(axis=1)).ravel().astype("float64")
    adata.obs["detected_genes"] = np.diff(counts.indptr)
    adata.uns["mechscape_coordinate_unit"] = "source pixels"
    if cancelled():
        raise RuntimeError("import cancelled")
    store.put_modality_table(adata, name=table_key)
    layer = ModalityLayer(
        id=digest,
        modality="spatial_transcriptomics",
        name=matrix_path.parent.name,
        element_keys=[table_key],
        coordinate_system=f"{table_key}_px",
        unit="source pixels",
        calibrated=False,
        source_reference=str(matrix_path),
        plugin_id=PLUGIN_ID,
        plugin_version=PLUGIN_VERSION,
        metadata={
            "n_spots": adata.n_obs, "n_genes": adata.n_vars,
            "positioned_spots": int(adata.obs["positioned"].sum()),
            "reference_image": inspection["reference_image"],
        },
    )
    document.modality_layers.append(layer)
    if not any(item.id == PLUGIN_ID and item.version == PLUGIN_VERSION for item in document.plugin_dependencies):
        document.plugin_dependencies.append(PluginDependency(id=PLUGIN_ID, version=PLUGIN_VERSION, sha256=""))
    try:
        save_workspace(store.path, document)
    except Exception:
        store.delete_element(table_key)
        raise
    return layer


def gene_values(store, layer: ModalityLayer, query: str, *, limit: int = 5000) -> dict[str, Any]:
    if layer.modality != "spatial_transcriptomics" or not layer.element_keys:
        raise ValueError("not a spatial transcriptomics layer")
    adata = store.sdata.tables[layer.element_keys[0]]
    query = query.strip().casefold()
    if not query:
        raise ValueError("choose a gene ID or symbol")
    names = list(adata.var["name"].astype(str))
    index = next((i for i, (identifier, symbol) in enumerate(zip(adata.var_names, names))
                  if identifier.casefold() == query or symbol.casefold() == query), None)
    if index is None:
        raise LookupError(f"gene {query!r} was not found")
    counts = np.asarray(adata.X[:limit, index].toarray()).ravel()
    points = np.asarray(adata.obsm["spatial"][:limit], dtype=float)
    return {
        "gene_id": str(adata.var_names[index]), "gene_name": names[index],
        "unit": "counts", "total_spots": adata.n_obs,
        "spots": [{"barcode": str(adata.obs_names[i]), "x": float(x), "y": float(y), "value": float(counts[i])}
                  for i, (x, y) in enumerate(points) if np.isfinite(x) and np.isfinite(y)],
    }


def map_registration_points(transform: dict, points: np.ndarray) -> np.ndarray:
    points = np.asarray(points, dtype=float)
    if transform.get("thin_plate_spline"):
        from mechscape.science.registration.tps import ThinPlateSpline
        model = ThinPlateSpline.from_dict(transform["thin_plate_spline"])
        mapped = np.full_like(points, np.nan)
        valid = np.isfinite(points).all(axis=1)
        indices = np.flatnonzero(valid)
        for start in range(0, len(indices), 2000):
            chunk = indices[start:start + 2000]
            mapped[chunk] = model(points[chunk])
        return mapped
    matrix = np.asarray(transform["affine"], dtype=float)
    return (matrix @ np.column_stack([points, np.ones(len(points))]).T).T[:, :2]


def registration_preview(layer: ModalityLayer, source_points: list, target_points: list, *, method: str = "affine", affine: list | None = None, smoothing: float = 0.0) -> dict[str, Any]:
    if layer.modality not in {"spatial_transcriptomics", "spatial_metabolomics"}:
        raise ValueError("not a spatial point modality layer")
    if method == "manual_affine":
        matrix = np.asarray(affine, dtype=float)
        if matrix.shape != (3, 3) or not np.isfinite(matrix).all() or not np.allclose(matrix[2], [0, 0, 1]):
            raise ValueError("manual affine must be a finite 3x3 homogeneous matrix")
        if abs(float(np.linalg.det(matrix[:2, :2]))) < 1e-18:
            raise ValueError("manual affine must be invertible")
        return {
            "method": "manual_affine",
            "source_coordinate_system": layer.coordinate_system,
            "target_coordinate_system": "stage_um",
            "affine": matrix.tolist(),
            "source_landmarks_px": [],
            "target_landmarks_um": [],
            "residual_vectors_um": [],
            "residuals_um": [],
            "rms_error_um": None,
        }
    if method not in {"affine", "tps", "similarity", "euclidean"}:
        raise ValueError("registration method must be affine, manual_affine, tps, similarity, or euclidean")
    source = np.asarray(source_points, dtype=float)
    target = np.asarray(target_points, dtype=float)
    minimum = 6 if method == "tps" else 4 if method == "affine" else 3
    if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 2 or not minimum <= len(source) <= 100:
        raise ValueError(f"{method} registration needs {minimum}..100 paired two-dimensional landmarks")
    if not np.isfinite(source).all() or not np.isfinite(target).all():
        raise ValueError("landmarks must have finite coordinates")
    if len(np.unique(source, axis=0)) != len(source) or len(np.unique(target, axis=0)) != len(target):
        raise ValueError("Landmark pairs must use distinct source and target positions")
    warp = None
    if method == "tps":
        from mechscape.science.registration.tps import ThinPlateSpline
        if not np.isfinite(smoothing) or smoothing < 0:
            raise ValueError("TPS smoothing must be finite and non-negative")
        if any(np.linalg.matrix_rank(points - points.mean(axis=0)) < 2 for points in (source, target)):
            raise ValueError("TPS landmarks must have non-collinear geometry")
        model = ThinPlateSpline(source, target, smoothing=smoothing)
        matrix = model.affine_part
        mapped = model(source)
        warp = model.to_dict()
    else:
        matrix = fit_affine(source, target, method)
        mapped = map_registration_points({"affine": matrix}, source)
    vectors = target - mapped
    residuals = np.linalg.norm(vectors, axis=1)
    return {
        "method": method,
        "source_coordinate_system": layer.coordinate_system,
        "target_coordinate_system": "stage_um",
        "affine": matrix.tolist(),
        "thin_plate_spline": warp,
        "source_landmarks_px": source.tolist(),
        "target_landmarks_um": target.tolist(),
        "residual_vectors_um": vectors.tolist(),
        "residuals_um": residuals.tolist(),
        "rms_error_um": float(np.sqrt(np.mean(residuals**2))),
    }


def commit_registration(store, layer_id: str, preview: dict[str, Any]) -> ModalityLayer:
    document = load_workspace(store.path)
    layer = next((item for item in document.modality_layers if item.id == layer_id), None)
    if layer is None or layer.modality not in {"spatial_transcriptomics", "spatial_metabolomics"}:
        raise ValueError("spatial point modality layer not found")
    if preview.get("source_coordinate_system") != layer.coordinate_system:
        raise ValueError("registration preview uses a different source coordinate system")
    transform = ModalityTransform(
        id=uuid4().hex[:12],
        method=preview["method"],
        source_coordinate_system=layer.coordinate_system,
        target_coordinate_system="stage_um",
        affine=preview["affine"],
        thin_plate_spline=preview.get("thin_plate_spline"),
        source_landmarks_px=preview["source_landmarks_px"],
        target_landmarks_um=preview["target_landmarks_um"],
        residuals_um=preview["residuals_um"],
        rms_error_um=preview["rms_error_um"],
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    layer.transforms.append(transform)
    layer.transform_ids.append(transform.id)
    layer.active_transform_id = transform.id
    layer.metadata["registration_pending"] = False
    save_workspace(store.path, document)
    return layer


def activate_registration(store, layer_id: str, transform_id: str | None) -> ModalityLayer:
    document = load_workspace(store.path)
    layer = next((item for item in document.modality_layers if item.id == layer_id), None)
    if layer is None or layer.modality not in {"spatial_transcriptomics", "spatial_metabolomics"}:
        raise ValueError("spatial point modality layer not found")
    if transform_id is not None and not any(item.id == transform_id for item in layer.transforms):
        raise ValueError("registration version not found")
    layer.active_transform_id = transform_id
    save_workspace(store.path, document)
    return layer


def spot_observations(store, layer: ModalityLayer, *, offset: int = 0, limit: int = 20000, frame: str = "source") -> dict[str, Any]:
    """Return one bounded page of source-pixel spots without densifying counts."""
    if layer.modality == "spatial_metabolomics":
        from mechscape.io.scils import spot_observations as msi_spots
        return msi_spots(store, layer, offset=offset, limit=limit, frame=frame)
    if layer.modality != "spatial_transcriptomics" or not layer.element_keys:
        raise ValueError("not a spatial transcriptomics layer")
    adata = store.sdata.tables[layer.element_keys[0]]
    end = min(offset + limit, adata.n_obs)
    points = np.asarray(adata.obsm["spatial"][offset:end], dtype=float)
    if frame == "stage_um":
        active = next((item for item in layer.transforms if item.id == layer.active_transform_id), None)
        if active is None:
            raise ValueError("commit and activate a registration before overlaying spots")
        points = map_registration_points(active.model_dump(), points)
    elif frame != "source":
        raise ValueError("frame must be source or stage_um")
    counts = np.asarray(adata.obs["total_counts"].iloc[offset:end], dtype=float)
    detected = np.asarray(adata.obs["detected_genes"].iloc[offset:end], dtype=int)
    return {
        "coordinate_system": "stage_um" if frame == "stage_um" else layer.coordinate_system,
        "unit": "um" if frame == "stage_um" else layer.unit,
        "total_spots": int(adata.n_obs),
        "positioned_spots": int(layer.metadata.get("positioned_spots", 0)),
        "offset": offset,
        "limit": limit,
        "spots": [
            {
                "barcode": str(adata.obs_names[offset + i]),
                "x": float(x), "y": float(y),
                "total_counts": float(counts[i]),
                "detected_genes": int(detected[i]),
            }
            for i, (x, y) in enumerate(points)
            if np.isfinite(x) and np.isfinite(y)
        ],
    }
