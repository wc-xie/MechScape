"""In-process server state: open stores, background jobs, progress streams."""

from __future__ import annotations

import asyncio
import io
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from mechscape.io.store import MechStore

IMAGE_KEY = "tissue"
TABLE_KEY = "mech"


@dataclass
class Job:
    id: str
    project: str
    stage: str
    status: str = "queued"  # queued | running | done | failed | skipped | cancelled
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    metrics: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    cancel_requested: bool = False
    _queue: "asyncio.Queue[dict]" = field(default_factory=asyncio.Queue, repr=False)
    _lease: Any = field(default=None, repr=False)
    _transaction: Any = field(default=None, repr=False)
    _store_path: Any = field(default=None, repr=False)
    _loop: Any = field(default=None, repr=False)

    def emit(self, **event: Any) -> None:
        if self._store_path is not None:
            from mechscape.io.atomic import atomic_json
            from mechscape.io.locking import runtime_path
            from mechscape.models.execution import RunRecord

            record = RunRecord(
                id=self.id,
                operation="legacy." + self.stage.replace(":", "."),
                operation_version="legacy",
                status=self.status
                if self.status in {"queued", "running", "done", "failed", "cancelled", "skipped"}
                else "failed",
                result=self.metrics,
                error=self.error,
            )
            try:
                atomic_json(
                    runtime_path(self._store_path) / "runs" / f"{self.id}.json",
                    record.model_dump(mode="json"),
                )
            finally:
                if self.finished is not None:
                    try:
                        if self._transaction is not None:
                            self._transaction.__exit__(
                                Exception if self.status in {"failed", "cancelled"} else None
                            )
                    finally:
                        self._transaction = None
                        if self._lease is not None:
                            self._lease.__exit__(None)
                            self._lease = None
        # Publish terminal events only after the project lease is released.
        payload = {"job": self.id, "stage": self.stage, "status": self.status, **event}
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, payload)
        else:
            self._queue.put_nowait(payload)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project": self.project,
            "stage": self.stage,
            "status": (
                "running" if self.finished is not None and self._lease is not None else self.status
            ),
            "metrics": self.metrics,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
            "seconds": round((self.finished or time.time()) - self.started, 2),
        }


class ServerState:
    """Holds the open stores and jobs for one server process."""

    def __init__(self) -> None:
        self.stores: dict[str, MechStore] = {}
        self.jobs: dict[str, Job] = {}
        self.registration_candidates: dict[str, dict[str, Any]] = {}
        self.read_only_paths: set[str] = set()

    # -- stores ------------------------------------------------------- #
    def open_store(self, path: str | Path) -> MechStore:
        from mechscape.io.project_root import resolve_store
        from mechscape.io.locking import ProjectLease
        from mechscape.io.transactions import require_clean

        candidate = resolve_store(path)
        with ProjectLease(candidate):
            require_clean(candidate)
            return self._open_store(candidate)

    def _open_store(self, path: str | Path) -> MechStore:
        from mechscape.io.store import MechStore

        from mechscape.io.project_root import resolve_store

        candidate = resolve_store(path)
        key = str(candidate.resolve())
        if key not in self.stores:
            self.stores[key] = MechStore.open(key)
        from mechscape.io.project_root import project_root_for_store

        root = project_root_for_store(candidate)
        if root:
            from mechscape.workflow.project import load_project

            config = load_project(root / "project.yaml")
            self.stores[key].manifest["_pipeline_config"] = config.model_dump(
                mode="json", by_alias=True
            )
            if config.import_scans:
                self.stores[key].manifest["_import_source"] = str(config.import_scans.base_dir)
        return self.stores[key]

    def get_store(self, key: str) -> MechStore:
        if key not in self.stores:
            return self.open_store(key)
        return self.stores[key]

    def reload(self, key: str) -> MechStore:
        from mechscape.io.store import MechStore

        self.stores[key] = MechStore.open(key)
        return self.stores[key]

    # -- jobs ------------------------------------------------------- #
    def new_job(self, project: str, stage: str) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], project=project, stage=stage)
        import base64
        from mechscape.io.locking import ProjectLease
        from mechscape.io.transactions import active_transaction

        try:
            path = Path(base64.urlsafe_b64decode(project + "=" * (-len(project) % 4)).decode())
        except (ValueError, UnicodeError):
            path = None
        if path is not None and path.is_absolute():
            job._store_path = path.resolve()
            job._lease = ProjectLease(path)
            job._lease.__enter__()
            transaction = active_transaction.get()
            if transaction is not None:
                transaction.deferred = True
                job._transaction = transaction
        try:
            job._loop = asyncio.get_running_loop()
        except RuntimeError:
            job._loop = None
        self.jobs[job.id] = job
        return job


# --------------------------------------------------------------------------- #
# read helpers used by the data endpoints
# --------------------------------------------------------------------------- #
def coarsest_image_png(store: MechStore, coord_system: str = "stage_um") -> tuple[bytes, dict]:
    from PIL import Image
    from spatialdata.transformations import get_transformation

    img = store.sdata.images[IMAGE_KEY]
    node = img[list(img.keys())[-1]] if hasattr(img, "keys") else img
    arr = node["image"] if hasattr(node, "__getitem__") and not hasattr(node, "data") else node
    data = np.asarray(getattr(arr, "data", arr))
    if data.ndim == 3:
        data = np.moveaxis(data, 0, -1)
    if data.dtype != np.uint8:
        data = np.clip(data, 0, 255).astype("uint8")
    buf = io.BytesIO()
    Image.fromarray(data).save(buf, format="PNG")

    h, w = data.shape[:2]
    try:
        full_w = int(np.asarray(img["scale0"]["image"].shape)[-1])
        full_h = int(np.asarray(img["scale0"]["image"].shape)[-2])
    except Exception:
        full_w, full_h = w, h
    seq = get_transformation(store.sdata.images[IMAGE_KEY], to_coordinate_system=coord_system)
    aff = seq.to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
    corners = np.array([[0, 0], [full_w, 0], [full_w, full_h], [0, full_h]], float)
    reg = (aff @ np.c_[corners, np.ones(4)].T).T[:, :2]
    bounds = {
        "min_x": float(reg[:, 0].min()),
        "max_x": float(reg[:, 0].max()),
        "min_y": float(reg[:, 1].min()),
        "max_y": float(reg[:, 1].max()),
    }
    return buf.getvalue(), {
        "width": w,
        "height": h,
        "full_width": full_w,
        "full_height": full_h,
        "affine": np.asarray(aff).tolist(),  # image-px -> coord_system
        "bounds_um": bounds,
        "coordinate_system": coord_system,
    }


def _frequency_layers(adata) -> dict[float, str]:
    """Return the frequency-to-layer map after an AnnData Zarr round trip."""
    import json

    raw = adata.uns.get("frequency_layers", {})
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = {}
    if not isinstance(raw, dict):
        return {}
    result: dict[float, str] = {}
    for frequency, layer in raw.items():
        try:
            result[float(frequency)] = str(layer)
        except (TypeError, ValueError):
            continue
    return result


def observation_matrix(
    adata, channels: list[str], frequency_hz: Optional[float] = None
) -> np.ndarray:
    """Resolve scalar or frequency-specific values without collapsing a sweep."""
    if frequency_hz is None:
        return np.asarray(adata[:, channels].X, dtype=float)
    layers = _frequency_layers(adata)
    match = next(
        (layer for value, layer in layers.items() if abs(value - frequency_hz) <= 1e-6), None
    )
    if match is None or match not in adata.layers:
        available = ", ".join(f"{value:g}" for value in sorted(layers)) or "none"
        raise ValueError(
            f"Frequency {frequency_hz:g} Hz is unavailable; available frequencies: {available}"
        )
    indices = [int(adata.var_names.get_loc(channel)) for channel in channels]
    base = np.asarray(adata[:, channels].X, dtype=float).copy()
    dynamic = np.asarray(adata.layers[match][:, indices], dtype=float)
    for output_column, source_column in enumerate(indices):
        dependent = "frequency_dependent" in adata.var.columns and bool(
            adata.var.iloc[source_column]["frequency_dependent"]
        )
        if dependent:
            base[:, output_column] = dynamic[:, output_column]
    return base


def sites_geojson(
    store: MechStore,
    *,
    collection_id: str = "",
    frequency_hz: Optional[float] = None,
    bbox: Optional[tuple[float, float, float, float]] = None,
    channels: Optional[list[str]] = None,
    limit: int = 100_000,
) -> dict:
    # A newly scaffolded import, an image-only project, or a failed first
    # processing run is still a valid workspace.  Let the desktop open it in
    # Process mode instead of turning the missing table into a generic 500.
    if TABLE_KEY not in store.sdata.tables:
        return {"type": "FeatureCollection", "features": [], "channels": []}
    from mechscape.application.processing.features import parameter_table

    ad = parameter_table(store)
    sp = np.asarray(ad.obsm["spatial"], dtype=float)
    available_channels = list(map(str, ad.var_names))
    selected_channels = channels or available_channels
    unknown = [channel for channel in selected_channels if channel not in ad.var_names]
    if unknown:
        raise ValueError(
            "Unknown measurement channel(s): " + ", ".join(repr(item) for item in unknown)
        )
    X = observation_matrix(ad, selected_channels, frequency_hz)
    mask = np.ones(ad.n_obs, dtype=bool)
    from mechscape.io.workspace import excluded_niche_ids

    excluded = excluded_niche_ids(store.path)
    mask &= ~ad.obs["niche_id"].astype(str).isin(excluded).to_numpy()
    if collection_id:
        if "collection_id" not in ad.obs:
            return {"type": "FeatureCollection", "features": [], "channels": channels}
        mask &= ad.obs["collection_id"].astype(str).to_numpy() == collection_id
    population = mask.copy()
    if bbox is not None:
        x0, y0, x1, y1 = bbox
        mask &= (
            (sp[:, 0] >= min(x0, x1))
            & (sp[:, 0] <= max(x0, x1))
            & (sp[:, 1] >= min(y0, y1))
            & (sp[:, 1] <= max(y0, y1))
        )
    selected = np.flatnonzero(mask)
    if len(selected) > limit:
        # At overview zoom the client deliberately requests a small display
        # sample.  Evenly sample the complete ordered selection instead of
        # returning the first acquisitions only, so every part of the tissue
        # remains represented and the result is deterministic.
        positions = np.linspace(0, len(selected) - 1, num=limit, dtype=np.int64)
        selected = selected[positions]
    edited = None
    if ORIGINAL_SPATIAL_KEY in ad.obsm:
        original = np.asarray(ad.obsm[ORIGINAL_SPATIAL_KEY], dtype=float)
        edited = ~np.isclose(sp, original).all(axis=1)
    feats = []
    for i in selected:
        props = {
            "niche_id": str(ad.obs.iloc[i].get("niche_id", i)),
            "label": str(ad.obs.iloc[i].get("label", "unknown")),
            "collection_id": str(ad.obs.iloc[i].get("collection_id", "")),
            "acquisition_id": str(ad.obs.iloc[i].get("acquisition_id", "")),
            "pixel_row": int(ad.obs.iloc[i].get("pixel_row", -1)),
            "pixel_column": int(ad.obs.iloc[i].get("pixel_column", -1)),
            "cell_width_um": float(ad.obs.iloc[i].get("sampling_x_um", 0.0)),
            "cell_height_um": float(ad.obs.iloc[i].get("sampling_y_um", 0.0)),
        }
        if edited is not None and edited[i]:
            props["position_edited"] = True
            props["original_x_um"] = float(original[i, 0])
            props["original_y_um"] = float(original[i, 1])
        for j, ch in enumerate(selected_channels):
            v = X[i, j]
            props[ch] = float(v) if np.isfinite(v) else None
        feature_set = ad.uns.get("mechanical_feature_set", {})
        active_feature = (
            next(
                (
                    index
                    for index, item in enumerate(feature_set.get("features", []))
                    if item["id"] == selected_channels[0]
                ),
                None,
            )
            if selected_channels
            else None
        )
        if active_feature is not None:
            from mechscape.application.processing.features import QUALITY

            props["mechanical_quality"] = QUALITY[
                int(ad.uns["mechanical_feature_quality"][i, active_feature])
            ]
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float(sp[i, 0]), float(sp[i, 1])]},
                "properties": props,
            }
        )
    context = next(
        (
            item
            for item in ad.uns.get("mechanical_feature_set", {}).get("features", [])
            if selected_channels and item["id"] == selected_channels[0]
        ),
        None,
    )
    finite = X[population, 0] if selected_channels else np.array([])
    finite = finite[np.isfinite(finite)]
    positive = finite[finite > 0]
    value_range = {
        "linear": np.percentile(finite, np.arange(101)).tolist() if len(finite) else [],
        "log": np.percentile(np.log10(positive), np.arange(101)).tolist() if len(positive) else [],
        "nonpositive": int((finite <= 0).sum()),
    }
    return {
        "type": "FeatureCollection",
        "features": feats,
        "feature_context": context,
        "value_range": value_range,
        "channels": selected_channels,
        "available_channels": available_channels,
        "total": int(mask.sum()),
        "excluded_total": len(excluded),
        "deleted_total": int(store.sdata.tables[DELETED_TABLE_KEY].n_obs)
        if DELETED_TABLE_KEY in store.sdata.tables
        else 0,
        "truncated": bool(mask.sum() > len(selected)),
        "frequency_hz": frequency_hz,
    }


# --------------------------------------------------------------------------- #
# manual niche placement
# --------------------------------------------------------------------------- #
ORIGINAL_SPATIAL_KEY = "spatial_original"
POSITION_EDIT_OP = "edit_niche_positions"
POSITION_EDIT_OP_VERSION = "1.0"


def _niche_index(ad) -> dict[str, int]:
    ids = (
        ad.obs["niche_id"].astype(str).to_numpy()
        if "niche_id" in ad.obs
        else np.arange(ad.n_obs).astype(str)
    )
    return {str(value): index for index, value in enumerate(ids)}


def _translate_site_shapes(store: MechStore, deltas: dict[int, tuple[float, float]]) -> bool:
    """Move the matching ``mech_sites`` footprints by the same stage-µm offsets."""
    from mechscape.io.store import SHAPES_KEY

    if not deltas or SHAPES_KEY not in store.sdata.shapes:
        return False
    import geopandas as gpd
    from shapely.affinity import translate

    shapes = store.sdata.shapes[SHAPES_KEY].copy()
    ad = store.sdata.tables[TABLE_KEY]
    by_id: dict[str, int] = {}
    if "niche_id" in shapes.columns:
        by_id = {str(value): row for row, value in enumerate(shapes["niche_id"].astype(str))}
    ids = ad.obs["niche_id"].astype(str).to_numpy() if "niche_id" in ad.obs else None
    geometry = list(shapes.geometry)
    changed = False
    for table_row, (dx, dy) in deltas.items():
        row = by_id.get(str(ids[table_row])) if ids is not None and by_id else table_row
        if row is None or row >= len(geometry):
            continue
        geometry[row] = translate(geometry[row], xoff=dx, yoff=dy)
        changed = True
    if not changed:
        return False
    # Replace geometry in place so the element keeps its existing coordinate
    # transformations (stage_um and, after registration, registered).
    shapes[shapes.geometry.name] = gpd.GeoSeries(geometry, index=shapes.index, crs=shapes.crs)
    store.sdata.shapes[SHAPES_KEY] = shapes
    store._write_element(SHAPES_KEY)
    return True


def update_site_positions(
    store: MechStore,
    positions: list[dict[str, Any]],
    *,
    reason: str = "",
) -> dict[str, Any]:
    """Persist user-edited niche centres in the ``stage_um`` frame.

    The first edit preserves the acquisition coordinates in
    ``obsm['spatial_original']`` so every manual placement can be audited and
    reverted.  ``obsm['spatial']`` stays canonical, which keeps spatial
    statistics, exports, and neighbour queries consistent with the display.
    """
    if TABLE_KEY not in store.sdata.tables:
        raise ValueError("this project has no measurement table")
    if not positions:
        raise ValueError("no niche positions supplied")
    ad = store.sdata.tables[TABLE_KEY]
    index = _niche_index(ad)
    spatial = np.array(ad.obsm["spatial"], dtype=float, copy=True)
    if ORIGINAL_SPATIAL_KEY not in ad.obsm:
        ad.obsm[ORIGINAL_SPATIAL_KEY] = spatial.copy()
    deltas: dict[int, tuple[float, float]] = {}
    unknown: list[str] = []
    for item in positions:
        niche_id = str(item.get("niche_id", ""))
        row = index.get(niche_id)
        if row is None:
            unknown.append(niche_id)
            continue
        x, y = float(item["x"]), float(item["y"])
        if not (np.isfinite(x) and np.isfinite(y)):
            raise ValueError(f"niche {niche_id!r} has a non-finite position")
        deltas[row] = (x - spatial[row, 0], y - spatial[row, 1])
        spatial[row] = (x, y)
    if unknown:
        raise ValueError("Unknown niche id(s): " + ", ".join(repr(item) for item in unknown[:10]))
    return _commit_positions(store, spatial, deltas, action="move", reason=reason)


def reset_site_positions(store: MechStore, niche_ids: Optional[list[str]] = None) -> dict[str, Any]:
    """Restore acquisition coordinates for ``niche_ids`` (or every niche)."""
    if TABLE_KEY not in store.sdata.tables:
        raise ValueError("this project has no measurement table")
    ad = store.sdata.tables[TABLE_KEY]
    if ORIGINAL_SPATIAL_KEY not in ad.obsm:
        return {"moved": 0, "niche_ids": [], "edited_total": 0}
    original = np.asarray(ad.obsm[ORIGINAL_SPATIAL_KEY], dtype=float)
    spatial = np.array(ad.obsm["spatial"], dtype=float, copy=True)
    index = _niche_index(ad)
    rows = (
        range(ad.n_obs) if not niche_ids else [index[i] for i in map(str, niche_ids) if i in index]
    )
    deltas: dict[int, tuple[float, float]] = {}
    for row in rows:
        if np.allclose(spatial[row], original[row]):
            continue
        deltas[row] = (original[row, 0] - spatial[row, 0], original[row, 1] - spatial[row, 1])
        spatial[row] = original[row]
    return _commit_positions(store, spatial, deltas, action="reset", reason="")


def _commit_positions(
    store: MechStore,
    spatial: np.ndarray,
    deltas: dict[int, tuple[float, float]],
    *,
    action: str,
    reason: str,
) -> dict[str, Any]:
    from mechscape.models.provenance import OpRecord

    ad = store.sdata.tables[TABLE_KEY]
    ids = (
        ad.obs["niche_id"].astype(str).to_numpy()
        if "niche_id" in ad.obs
        else np.arange(ad.n_obs).astype(str)
    )
    if not deltas:
        return {"moved": 0, "niche_ids": [], "edited_total": _edited_total(ad)}
    ad.obsm["spatial"] = spatial
    shapes_updated = _translate_site_shapes(store, deltas)
    moved_ids = [str(ids[row]) for row in deltas]
    shifts = np.array([np.hypot(*delta) for delta in deltas.values()], dtype=float)
    metrics = {
        "moved": len(deltas),
        "max_shift_um": float(shifts.max()),
        "mean_shift_um": float(shifts.mean()),
        "edited_total": _edited_total(ad),
        "shapes_updated": shapes_updated,
    }
    store.add_provenance(
        OpRecord(
            op=POSITION_EDIT_OP,
            op_version=POSITION_EDIT_OP_VERSION,
            params={"action": action, "reason": reason, "coordinate_system": "stage_um"},
            outputs={"table": TABLE_KEY, "obsm": ["spatial", ORIGINAL_SPATIAL_KEY]},
            metrics={**metrics, "niche_ids": moved_ids[:500]},
        )
    )
    return {**metrics, "niche_ids": moved_ids}


def _edited_total(ad) -> int:
    if ORIGINAL_SPATIAL_KEY not in ad.obsm:
        return 0
    current = np.asarray(ad.obsm["spatial"], dtype=float)
    original = np.asarray(ad.obsm[ORIGINAL_SPATIAL_KEY], dtype=float)
    return int((~np.isclose(current, original).all(axis=1)).sum())


# --------------------------------------------------------------------------- #
# reversible niche deletion
# --------------------------------------------------------------------------- #
DELETED_TABLE_KEY = "mech_deleted"
DELETE_OP = "delete_niches"
DELETE_OP_VERSION = "1.0"
_ARCHIVE_COLUMNS = ("deleted_at", "deletion_reason", "deleted_shape_index", "deleted_shape_json")


def _harmonize_obsm(left, right) -> None:
    """Give two slices of the measurement table the same ``obsm`` keys."""
    for source, target in ((left, right), (right, left)):
        for key in list(source.obsm.keys()):
            if key not in target.obsm:
                fallback = target.obsm["spatial"] if key == ORIGINAL_SPATIAL_KEY else None
                if fallback is None:
                    del source.obsm[key]
                else:
                    target.obsm[key] = np.array(fallback, dtype=float, copy=True)


def _concat_tables(left, right):
    import anndata

    _harmonize_obsm(left, right)
    merged = anndata.concat(
        [left, right],
        axis=0,
        join="outer",
        merge="same",
        uns_merge="first",
        index_unique=None,
    )
    for key, value in left.uns.items():
        merged.uns.setdefault(key, value)
    if "instance_id" in merged.obs:
        order = np.argsort(merged.obs["instance_id"].to_numpy(), kind="stable")
        merged = merged[order].copy()
    return merged


def _shape_rows(store: MechStore, ad, rows: list[int]) -> dict[int, tuple[Any, str, str]]:
    """Map table rows to (shape index, geometry WKT, other columns as JSON)."""
    import json

    from mechscape.io.store import SHAPES_KEY

    if SHAPES_KEY not in store.sdata.shapes:
        return {}
    shapes = store.sdata.shapes[SHAPES_KEY]
    result: dict[int, tuple[Any, str, str]] = {}
    ids = ad.obs["niche_id"].astype(str).to_numpy() if "niche_id" in ad.obs else None
    by_id = {}
    if ids is not None and "niche_id" in shapes.columns:
        by_id = {
            str(value): label for label, value in zip(shapes.index, shapes["niche_id"].astype(str))
        }
    instance = ad.obs["instance_id"].to_numpy() if "instance_id" in ad.obs else np.arange(ad.n_obs)
    for row in rows:
        label = by_id.get(str(ids[row])) if by_id else instance[row]
        if label is None or label not in shapes.index:
            continue
        record = shapes.loc[label]
        extras = {
            str(column): (
                None
                if pd.isna(record[column])
                else record[column].item()
                if hasattr(record[column], "item")
                else record[column]
            )
            for column in shapes.columns
            if column != shapes.geometry.name
        }
        result[row] = (label, record[shapes.geometry.name].wkt, json.dumps(extras, default=str))
    return result


def deleted_sites_json(store: MechStore) -> dict[str, Any]:
    if DELETED_TABLE_KEY not in store.sdata.tables:
        return {"niches": [], "total": 0}
    archive = store.sdata.tables[DELETED_TABLE_KEY]
    coords = np.asarray(archive.obsm["spatial"], dtype=float)
    ids = archive.obs["niche_id"].astype(str).to_numpy()
    deleted_at = archive.obs.get("deleted_at")
    niches = [
        {
            "niche_id": str(ids[i]),
            "x": float(coords[i, 0]),
            "y": float(coords[i, 1]),
            "collection_id": str(archive.obs.iloc[i].get("collection_id", "")),
            "deleted_at": str(deleted_at.iloc[i]) if deleted_at is not None else "",
        }
        for i in range(archive.n_obs)
    ]
    return {"niches": niches, "total": len(niches)}


def delete_sites(store: MechStore, niche_ids: list[str], *, reason: str = "") -> dict[str, Any]:
    """Move niches from the measurement table into the restorable archive table."""
    from datetime import datetime, timezone

    from mechscape.models.provenance import OpRecord
    from mechscape.io.store import SHAPES_KEY

    if TABLE_KEY not in store.sdata.tables:
        raise ValueError("this project has no measurement table")
    requested = list(dict.fromkeys(map(str, niche_ids)))
    if not requested:
        raise ValueError("no niches to delete")
    ad = store.sdata.tables[TABLE_KEY]
    index = _niche_index(ad)
    unknown = [item for item in requested if item not in index]
    if unknown:
        raise ValueError("Unknown niche id(s): " + ", ".join(repr(item) for item in unknown[:10]))
    rows = sorted(index[item] for item in requested)
    if len(rows) >= ad.n_obs:
        raise ValueError("a project must keep at least one niche")
    mask = np.zeros(ad.n_obs, dtype=bool)
    mask[rows] = True
    shapes_by_row = _shape_rows(store, ad, rows)

    removed = ad[mask].copy()
    kept = ad[~mask].copy()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    removed.obs["deleted_at"] = now
    removed.obs["deletion_reason"] = reason
    removed.obs["deleted_shape_index"] = [
        str(shapes_by_row[row][0]) if row in shapes_by_row else "" for row in rows
    ]
    removed.obs["deleted_shape_json"] = [json_dumps_shape(shapes_by_row.get(row)) for row in rows]
    archive = removed
    if DELETED_TABLE_KEY in store.sdata.tables:
        archive = _concat_tables(store.sdata.tables[DELETED_TABLE_KEY].copy(), removed)

    store.sdata.tables[DELETED_TABLE_KEY] = archive
    store._write_element(DELETED_TABLE_KEY)
    store.sdata.tables[TABLE_KEY] = kept
    if shapes_by_row and SHAPES_KEY in store.sdata.shapes:
        shapes = store.sdata.shapes[SHAPES_KEY]
        drop = [value[0] for value in shapes_by_row.values()]
        remaining = shapes.drop(index=drop)
        remaining.attrs = dict(shapes.attrs)
        store.sdata.shapes[SHAPES_KEY] = remaining
        store._write_element(SHAPES_KEY)
    metrics = {
        "deleted": len(rows),
        "remaining": int(kept.n_obs),
        "archived_total": int(archive.n_obs),
    }
    store.add_provenance(
        OpRecord(
            op=DELETE_OP,
            op_version=DELETE_OP_VERSION,
            params={"action": "delete", "reason": reason},
            outputs={"table": TABLE_KEY, "archive": DELETED_TABLE_KEY},
            metrics={**metrics, "niche_ids": requested[:500]},
        )
    )
    return {**metrics, "niche_ids": requested}


def json_dumps_shape(entry: Optional[tuple[Any, str, str]]) -> str:
    import json

    if entry is None:
        return ""
    return json.dumps({"wkt": entry[1], "columns": json.loads(entry[2])})


def restore_deleted_sites(
    store: MechStore, niche_ids: Optional[list[str]] = None
) -> dict[str, Any]:
    """Return archived niches (all when ``niche_ids`` is empty) to the table."""
    import json

    import geopandas as gpd
    from shapely import wkt as shapely_wkt
    from shapely.geometry import Point

    from mechscape.models.provenance import OpRecord
    from mechscape.io.store import SHAPES_KEY

    if DELETED_TABLE_KEY not in store.sdata.tables or TABLE_KEY not in store.sdata.tables:
        return {"restored": 0, "niche_ids": [], "archived_total": 0}
    archive = store.sdata.tables[DELETED_TABLE_KEY]
    ids = archive.obs["niche_id"].astype(str).to_numpy()
    wanted = set(map(str, niche_ids or [])) or set(ids)
    mask = np.isin(ids, list(wanted))
    if not mask.any():
        return {"restored": 0, "niche_ids": [], "archived_total": int(archive.n_obs)}
    back = archive[mask].copy()
    remaining = archive[~mask].copy()
    shape_index = (
        back.obs["deleted_shape_index"].astype(str).tolist()
        if "deleted_shape_index" in back.obs
        else []
    )
    shape_json = (
        back.obs["deleted_shape_json"].astype(str).tolist()
        if "deleted_shape_json" in back.obs
        else []
    )
    for column in _ARCHIVE_COLUMNS:
        if column in back.obs:
            del back.obs[column]
    merged = _concat_tables(store.sdata.tables[TABLE_KEY].copy(), back)
    store.sdata.tables[TABLE_KEY] = merged

    shapes_restored = 0
    if SHAPES_KEY in store.sdata.shapes and shape_json:
        shapes = store.sdata.shapes[SHAPES_KEY]
        geometries, records, labels = [], [], []
        coords = np.asarray(back.obsm["spatial"], dtype=float)
        for position, (label, payload) in enumerate(zip(shape_index, shape_json)):
            if not payload:
                continue
            data = json.loads(payload)
            geometry = (
                shapely_wkt.loads(data["wkt"]) if data.get("wkt") else Point(*coords[position])
            )
            geometries.append(geometry)
            records.append(data.get("columns", {}))
            labels.append(type(shapes.index[0])(label) if len(shapes.index) else label)
        if geometries:
            addition = gpd.GeoDataFrame(records, geometry=geometries, index=labels, crs=shapes.crs)
            addition = (
                addition.rename_geometry(shapes.geometry.name)
                if shapes.geometry.name != "geometry"
                else addition
            )
            combined = gpd.GeoDataFrame(
                pd.concat([shapes, addition]), geometry=shapes.geometry.name, crs=shapes.crs
            )
            combined = combined.sort_index()
            combined.attrs = dict(shapes.attrs)
            store.sdata.shapes[SHAPES_KEY] = combined
            store._write_element(SHAPES_KEY)
            shapes_restored = len(geometries)

    if remaining.n_obs:
        store.sdata.tables[DELETED_TABLE_KEY] = remaining
        store._write_element(DELETED_TABLE_KEY)
    else:
        store.delete_element(DELETED_TABLE_KEY)
    restored_ids = [str(item) for item in ids[mask]]
    metrics = {
        "restored": len(restored_ids),
        "archived_total": int(remaining.n_obs),
        "shapes_restored": shapes_restored,
        "total": int(merged.n_obs),
    }
    store.add_provenance(
        OpRecord(
            op=DELETE_OP,
            op_version=DELETE_OP_VERSION,
            params={"action": "restore"},
            outputs={"table": TABLE_KEY, "archive": DELETED_TABLE_KEY},
            metrics={**metrics, "niche_ids": restored_ids[:500]},
        )
    )
    return {**metrics, "niche_ids": restored_ids}


def scan_catalog_json(store: MechStore, coord_system: str = "stage_um") -> dict[str, Any]:
    """Return collection metadata and lightweight acquisition footprints."""
    from spatialdata.transformations import get_transformation

    from mechscape.io.qi import image_corners

    from mechscape.application.processing.features import feature_catalog

    catalog = feature_catalog(store, store.manifest.get("scan_catalog", {}))
    acquisitions: list[dict[str, Any]] = []
    for source in catalog.get("acquisitions", []):
        item = {
            key: source.get(key)
            for key in (
                "id",
                "collection_id",
                "timestamp",
                "method",
                "source_label",
                "positioned",
                "processed",
                "position_um",
                "size_um",
                "grid",
                "sampling_um",
                "angle_rad",
                "reflected",
                "channels",
                "default_quantity",
                "warnings",
            )
        }
        item["corners"] = None
        element = source.get("element")
        if source.get("positioned") and element in store.sdata.images:
            try:
                transform = get_transformation(
                    store.sdata.images[element], to_coordinate_system=coord_system
                )
            except Exception as exc:
                raise ValueError(
                    f"Scan {source.get('id')} is not available in coordinate system {coord_system!r}"
                ) from exc
            grid = source.get("grid", {})
            item["corners"] = image_corners(transform, int(grid.get("x", 1)), int(grid.get("y", 1)))
        acquisitions.append(item)
    return {
        "schema_version": catalog.get("schema_version", ""),
        "collections": catalog.get("collections", []),
        "acquisitions": acquisitions,
        "channel_specs": catalog.get("channel_specs", []),
        "frequencies_hz": catalog.get("frequencies_hz", []),
        "warnings": catalog.get("warnings", []),
        "coordinate_system": coord_system,
    }


def scans_json(
    store: MechStore,
    *,
    collection_id: str = "",
    bbox: Optional[tuple[float, float, float, float]] = None,
    coord_system: str = "stage_um",
) -> dict[str, Any]:
    catalog = scan_catalog_json(store, coord_system)
    known = {str(item.get("id")) for item in catalog["collections"]}
    if collection_id and collection_id not in known:
        raise LookupError(f"No scan collection named {collection_id!r}")
    items = [
        item
        for item in catalog["acquisitions"]
        if not collection_id or item.get("collection_id") == collection_id
    ]
    if bbox is not None:
        x0, y0, x1, y1 = bbox
        left, right = min(x0, x1), max(x0, x1)
        bottom, top = min(y0, y1), max(y0, y1)
        items = [
            item
            for item in items
            if item.get("corners")
            and not (
                max(point[0] for point in item["corners"]) < left
                or min(point[0] for point in item["corners"]) > right
                or max(point[1] for point in item["corners"]) < bottom
                or min(point[1] for point in item["corners"]) > top
            )
        ]
    return {
        "scans": items,
        "collection_id": collection_id or None,
        "coordinate_system": coord_system,
    }


def scan_image_png(
    store: MechStore,
    scan_id: str,
    quantity: str,
    *,
    frequency_hz: Optional[float] = None,
    low: float = 2.0,
    high: float = 98.0,
    palette: str = "viridis",
    coord_system: str = "stage_um",
) -> tuple[bytes, dict[str, Any]]:
    """Render one compact scan map and retain its exact spatial quadrilateral."""
    from PIL import Image
    from spatialdata.transformations import get_transformation

    from mechscape.io.qi import image_corners

    from mechscape.application.processing.features import feature_catalog

    catalog = feature_catalog(store, store.manifest.get("scan_catalog", {}))
    scan = next(
        (item for item in catalog.get("acquisitions", []) if item.get("id") == scan_id), None
    )
    if scan is None:
        raise LookupError(f"No scan named {scan_id!r}")
    candidates = [item for item in scan.get("channels", []) if item.get("quantity") == quantity]
    if frequency_hz is None:
        static = [item for item in candidates if item.get("frequency_hz") is None]
        if static:
            selected = static[0]
        elif candidates:
            available = sorted({float(item["frequency_hz"]) for item in candidates})
            raise ValueError(
                f"Scan quantity {quantity!r} requires frequency_hz; available frequencies: "
                + ", ".join(f"{value:g}" for value in available)
            )
        else:
            raise ValueError(f"Scan quantity {quantity!r} is unavailable for {scan_id!r}")
    else:
        selected = next(
            (
                item
                for item in candidates
                if item.get("frequency_hz") is not None
                and abs(float(item["frequency_hz"]) - frequency_hz) <= 1e-6
            ),
            None,
        )
        if selected is None:
            raise ValueError(f"{quantity!r} at {frequency_hz:g} Hz is unavailable for {scan_id!r}")
    element = scan.get("element")
    if not element or element not in store.sdata.images:
        raise LookupError(f"Stored scan image for {scan_id!r} is missing")
    image = store.sdata.images[element]
    array_node = image["scale0"]["image"] if hasattr(image, "keys") else image
    data = np.asarray(getattr(array_node, "data", array_node), dtype=float)
    index = int(selected.get("index", -1))
    if selected.get("preprocess"):
        from mechscape.application.processing.features import parameter_table

        table = parameter_table(store)
        mask = table.obs["acquisition_id"].astype(str).to_numpy() == scan_id
        subset = table[mask]
        scalar = np.full((int(scan["grid"]["y"]), int(scan["grid"]["x"])), np.nan)
        values = observation_matrix(subset, [quantity], frequency_hz).reshape(-1).copy()
        from mechscape.io.workspace import excluded_niche_ids

        values[
            subset.obs["niche_id"].astype(str).isin(excluded_niche_ids(store.path)).to_numpy()
        ] = np.nan
        for (_, row), value in zip(subset.obs.iterrows(), values):
            scalar[int(row["pixel_row"]), int(row["pixel_column"])] = value
    else:
        if data.ndim != 3 or index < 0 or index >= data.shape[0]:
            raise ValueError(f"Stored channel index is invalid for scan {scan_id!r}")
        scalar = data[index].copy()
        from mechscape.io.workspace import excluded_niche_ids

        table = store.sdata.tables.get("mech")
        excluded = excluded_niche_ids(store.path)
        if (
            table is not None
            and excluded
            and {"acquisition_id", "pixel_row", "pixel_column"}.issubset(table.obs.columns)
        ):
            masked = table.obs[
                (table.obs["acquisition_id"].astype(str) == scan_id)
                & table.obs["niche_id"].astype(str).isin(excluded)
            ]
            for _, row in masked.iterrows():
                y, x = int(row["pixel_row"]), int(row["pixel_column"])
                if 0 <= y < scalar.shape[0] and 0 <= x < scalar.shape[1]:
                    scalar[y, x] = np.nan
    finite = scalar[np.isfinite(scalar)]
    if finite.size:
        vmin, vmax = np.nanpercentile(finite, [low, high])
        if not np.isfinite(vmin) or not np.isfinite(vmax) or vmax <= vmin:
            vmin, vmax = float(np.nanmin(finite)), float(np.nanmax(finite))
        if vmax <= vmin:
            vmax = vmin + 1.0
    else:
        vmin, vmax = 0.0, 1.0
    normalized = np.clip((scalar - vmin) / (vmax - vmin), 0.0, 1.0)
    try:
        from matplotlib import colormaps

        rgba = np.asarray(
            colormaps.get_cmap(palette)(np.nan_to_num(normalized, nan=0.0)) * 255,
            dtype="uint8",
        )
    except Exception:
        gray = np.asarray(np.nan_to_num(normalized, nan=0.0) * 255, dtype="uint8")
        rgba = np.stack([gray, gray, gray, np.full_like(gray, 255)], axis=-1)
    rgba[~np.isfinite(scalar), 3] = 0
    output = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(output, format="PNG")

    corners = None
    if scan.get("positioned"):
        try:
            transform = get_transformation(image, to_coordinate_system=coord_system)
        except Exception as exc:
            raise ValueError(
                f"Scan {scan_id!r} is not available in coordinate system {coord_system!r}"
            ) from exc
        corners = image_corners(transform, int(scalar.shape[1]), int(scalar.shape[0]))
    return output.getvalue(), {
        "scan_id": scan_id,
        "collection_id": scan.get("collection_id"),
        "quantity": quantity,
        "frequency_hz": frequency_hz,
        "label": selected.get("label", quantity),
        "unit": selected.get("unit", ""),
        "width": int(scalar.shape[1]),
        "height": int(scalar.shape[0]),
        "value_min": float(vmin),
        "value_max": float(vmax),
        "low_percentile": low,
        "high_percentile": high,
        "palette": palette,
        "corners": corners,
        "coordinate_system": coord_system if corners else f"{scan_id}_local",
    }


def qi_rois_json(store: MechStore, coord_system: str = "stage_um") -> dict:
    """Return the QI catalog with footprints transformed for the canvas."""
    from spatialdata.transformations import get_transformation

    from mechscape.io.qi import image_corners

    catalog = store.manifest.get("qi_catalog", {})
    result: list[dict[str, Any]] = []
    for source_roi in catalog.get("rois", []):
        roi = {
            key: source_roi.get(key)
            for key in (
                "id",
                "timestamp",
                "label",
                "source_label",
                "positioned",
                "processed",
                "position_um",
                "size_um",
                "channels",
                "default_channel",
                "warnings",
            )
        }
        roi["source_status"] = sorted(source_roi.get("sources", {}))
        roi["corners"] = None
        roi["channel_corners"] = {}
        if source_roi.get("positioned"):
            for source in source_roi.get("sources", {}).values():
                if not isinstance(source, dict):
                    continue
                element = source.get("element")
                if not element or element not in store.sdata.images:
                    continue
                try:
                    transform = get_transformation(
                        store.sdata.images[element], to_coordinate_system=coord_system
                    )
                except Exception as exc:
                    raise ValueError(
                        f"QI ROI {source_roi.get('id')} is not available in coordinate system {coord_system!r}"
                    ) from exc
                corners = image_corners(transform, int(source["width"]), int(source["height"]))
                if roi["corners"] is None:
                    roi["corners"] = corners
                for channel in source.get("channel_indices", {}):
                    roi["channel_corners"].setdefault(str(channel), corners)
        result.append(roi)
    return {
        "rois": result,
        "channel_meta": catalog.get("channel_meta", {}),
        "default_channel": catalog.get("default_channel", ""),
        "warnings": catalog.get("warnings", []),
        "coordinate_system": coord_system,
    }


def _qi_channel_array(store: MechStore, roi: dict[str, Any], channel: str) -> Optional[np.ndarray]:
    for source in roi.get("sources", {}).values():
        if not isinstance(source, dict) or channel not in source.get("channel_indices", {}):
            continue
        element = source.get("element")
        if not element or element not in store.sdata.images:
            return None
        image = store.sdata.images[element]
        node = image["scale0"]["image"] if hasattr(image, "keys") else image
        index = int(source["channel_indices"][channel])
        data = getattr(node, "data", node)
        if len(getattr(data, "shape", ())) != 3 or index >= data.shape[0]:
            return None
        return np.asarray(data[index], dtype=float)
    return None


def qi_channel_range(
    store: MechStore,
    channel: str,
    *,
    low: float = 2.0,
    high: float = 98.0,
    max_samples: int = 400_000,
    log: bool = False,
) -> dict[str, Any]:
    """Pooled percentile range of one QI channel across every positioned ROI.

    With ``log`` the percentiles are taken over strictly positive values, which
    is what a log-scaled display of moduli spanning several decades needs.
    """
    catalog = store.manifest.get("qi_catalog", {})
    rois = [roi for roi in catalog.get("rois", []) if roi.get("positioned")]
    per_roi = max(1, max_samples // max(len(rois), 1))
    rng = np.random.default_rng(0)
    pooled: list[np.ndarray] = []
    used = 0
    for roi in rois:
        values = _qi_channel_array(store, roi, channel)
        if values is None:
            continue
        finite = values[np.isfinite(values)]
        if log:
            finite = finite[finite > 0]
        if not finite.size:
            continue
        used += 1
        if finite.size > per_roi:
            finite = rng.choice(finite, per_roi, replace=False)
        pooled.append(finite)
    if not pooled:
        raise ValueError(f"No positioned QI map provides channel {channel!r}")
    values = np.concatenate(pooled)
    vmin, vmax = (float(item) for item in np.percentile(values, [low, high]))
    if vmax <= vmin:
        vmin, vmax = float(values.min()), float(values.max())
        if vmax <= vmin:
            vmax = vmin + 1.0
    meta = catalog.get("channel_meta", {}).get(channel, {})
    return {
        "channel": channel,
        "channel_label": meta.get("label", channel),
        "unit": meta.get("unit", ""),
        "value_min": vmin,
        "value_max": vmax,
        "low_percentile": low,
        "high_percentile": high,
        "n_rois": used,
        "log": bool(log),
    }


def qi_image_png(
    store: MechStore,
    roi_id: str,
    channel: str,
    *,
    low: float = 2.0,
    high: float = 98.0,
    palette: str = "viridis",
    coord_system: str = "stage_um",
    vmin: Optional[float] = None,
    vmax: Optional[float] = None,
    log: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Render one scalar QI channel as an RGBA PNG plus spatial metadata.

    ``vmin``/``vmax`` override the per-map percentile contrast so several maps
    rendered together on the canvas share one colour scale.
    """
    from PIL import Image
    from spatialdata.transformations import get_transformation

    from mechscape.io.qi import image_corners

    catalog = store.manifest.get("qi_catalog", {})
    roi = next((item for item in catalog.get("rois", []) if item.get("id") == roi_id), None)
    if roi is None:
        raise LookupError(f"No QI ROI named {roi_id!r}")
    selected_source = None
    for source in roi.get("sources", {}).values():
        if isinstance(source, dict) and channel in source.get("channel_indices", {}):
            selected_source = source
            break
    if selected_source is None:
        raise ValueError(f"QI channel {channel!r} is not available for ROI {roi_id!r}")
    element = selected_source.get("element")
    if not element or element not in store.sdata.images:
        raise LookupError(f"Stored QI image for ROI {roi_id!r} is missing")
    image = store.sdata.images[element]
    array_node = image["scale0"]["image"] if hasattr(image, "keys") else image
    data = np.asarray(getattr(array_node, "data", array_node), dtype=float)
    index = int(selected_source["channel_indices"][channel])
    if data.ndim != 3 or index >= data.shape[0]:
        raise ValueError(f"Stored QI channel index is invalid for ROI {roi_id!r}")
    scalar = data[index]
    if log:
        # Non-positive values have no logarithm; render them transparent.
        scalar = np.where(scalar > 0, scalar, np.nan)
    finite = scalar[np.isfinite(scalar)]
    absolute = (
        vmin is not None
        and vmax is not None
        and np.isfinite(vmin)
        and np.isfinite(vmax)
        and vmax > vmin
    )
    if absolute:
        vmin, vmax = float(vmin), float(vmax)
    elif finite.size:
        vmin, vmax = np.nanpercentile(finite, [low, high])
        if not np.isfinite(vmin) or not np.isfinite(vmax) or vmax <= vmin:
            vmin, vmax = float(np.nanmin(finite)), float(np.nanmax(finite))
        if vmax <= vmin:
            vmax = vmin + 1.0
    else:
        vmin, vmax = 0.0, 1.0
    if log and vmin > 0 and vmax > vmin:
        with np.errstate(invalid="ignore", divide="ignore"):
            normalized = np.clip(
                (np.log10(scalar) - np.log10(vmin)) / (np.log10(vmax) - np.log10(vmin)), 0.0, 1.0
            )
    else:
        normalized = np.clip((scalar - vmin) / (vmax - vmin), 0.0, 1.0)
    try:
        from matplotlib import colormaps

        cmap = colormaps.get_cmap(palette)
        rgba = np.asarray(cmap(np.nan_to_num(normalized, nan=0.0)) * 255, dtype="uint8")
    except Exception:
        gray = np.asarray(np.nan_to_num(normalized, nan=0.0) * 255, dtype="uint8")
        rgba = np.stack([gray, gray, gray, np.full_like(gray, 255)], axis=-1)
    rgba[~np.isfinite(scalar), 3] = 0
    buffer = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buffer, format="PNG")

    corners = None
    if roi.get("positioned"):
        try:
            transform = get_transformation(image, to_coordinate_system=coord_system)
        except Exception as exc:
            raise ValueError(
                f"QI ROI {roi_id!r} is not available in coordinate system {coord_system!r}"
            ) from exc
        corners = image_corners(
            transform, int(selected_source["width"]), int(selected_source["height"])
        )
    channel_meta = catalog.get("channel_meta", {}).get(channel, {})
    return buffer.getvalue(), {
        "roi_id": roi_id,
        "channel": channel,
        "channel_label": channel_meta.get("label", channel),
        "unit": channel_meta.get("unit", ""),
        "width": int(scalar.shape[1]),
        "height": int(scalar.shape[0]),
        "low_percentile": low,
        "high_percentile": high,
        "value_min": float(vmin),
        "value_max": float(vmax),
        "palette": palette,
        "log": bool(log),
        "corners": corners,
        "coordinate_system": coord_system if corners else f"{roi_id}_local",
    }
