"""
The one store: a ``SpatialData`` ``.zarr`` (OME-NGFF) per sample.

    sdata.images["tissue"]      merged optical image, multiscale, lazy
    sdata.tables["mech"]        mechanomics AnnData (sites x channels)
    sdata.shapes["mech_sites"]  niche footprints
    sdata.attrs["mechscape"]    manifest: schema version, sample id, provenance mirror

Coordinate systems: ``stage_um`` (the shared sample-surface frame retained
under its historical name) and,
after stage 3, ``registered``.

Every mutator writes just the touched element back to disk (incremental
``write_element`` / ``write_transformations``), so re-running a late stage does
not rewrite a multi-GB image.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
from typing import Any, Optional

import numpy as np
from anndata import AnnData
from spatialdata import SpatialData
from spatialdata.models import Image2DModel, ShapesModel, TableModel
from spatialdata.transformations import (
    BaseTransformation,
    Identity,
    Sequence,
    get_transformation,
    set_transformation,
)

from mechscape import COORD_REGISTERED, COORD_STAGE_UM, __version__
from mechscape.models.provenance import OpRecord, record_op
from mechscape.science.spatial import pixel_to_stage_um

IMAGE_KEY = "tissue"
TABLE_KEY = "mech"
SHAPES_KEY = "mech_sites"
QI_SHAPES_KEY = "qi_rois"
SCAN_SHAPES_KEY = "scan_footprints"
SCHEMA_VERSION = "0.1"
_MANIFEST_KEY = "mechscape"


def _needs_json(val: Any) -> bool:
    """True for values AnnData's zarr writer can't serialise: mappings, or
    sequences that contain mappings / nested sequences.  Flat primitive lists
    (e.g. a frequency axis) are fine and pass through unchanged."""
    if isinstance(val, dict):
        return True
    if isinstance(val, (list, tuple)):
        return any(isinstance(x, (dict, list, tuple)) for x in val)
    return False


def _jsonify_uns(adata: AnnData) -> None:
    """Store un-writable nested ``uns`` values as JSON strings (callers round-trip
    with ``json.loads``); leave writable values (flat lists, scalars) alone."""
    for key, val in list(adata.uns.items()):
        if _needs_json(val):
            adata.uns[key] = json.dumps(val, default=str)


_ZARR_MARKERS = (".zgroup", ".zattrs", "zarr.json", "zmetadata")


def is_zarr_store(path: str | Path) -> bool:
    """True if ``path`` is a directory that looks like a (spatialdata) zarr store."""
    p = Path(path)
    return p.is_dir() and any((p / m).exists() for m in _ZARR_MARKERS)


def remove_appledouble_files(path: str | Path, *, recursive: bool = True) -> int:
    """Remove macOS ``._*`` companions from one generated Zarr hierarchy.

    SMB and external volumes can materialize extended attributes as AppleDouble
    files.  They are not Zarr data, and Zarr 2 metadata consolidation can
    misinterpret ``._.zattrs`` as the key ``/_/zattrs``.  Only generated
    companions inside the exact store path are removed; source data is never
    traversed.
    """
    root = Path(path)
    if not root.is_dir():
        return 0
    removed = 0
    if not recursive:
        for candidate in root.iterdir():
            if not candidate.name.startswith("._"):
                continue
            if candidate.is_symlink() or candidate.is_file():
                candidate.unlink(missing_ok=True)
            else:
                shutil.rmtree(candidate, ignore_errors=True)
            if not candidate.exists():
                removed += 1
        return removed
    for current, directories, files in os.walk(root, topdown=False):
        folder = Path(current)
        for name in files:
            if not name.startswith("._"):
                continue
            try:
                (folder / name).unlink()
                removed += 1
            except FileNotFoundError:
                # Directory enumeration on SMB can briefly outlive the entry.
                pass
        for name in directories:
            if not name.startswith("._"):
                continue
            candidate = folder / name
            if candidate.is_symlink():
                candidate.unlink(missing_ok=True)
            else:
                shutil.rmtree(candidate, ignore_errors=True)
            if not candidate.exists():
                removed += 1
    return removed


class MechStore:
    """Thin wrapper around a per-sample ``SpatialData`` zarr store."""

    def __init__(self, path: Path, sdata: SpatialData) -> None:
        self.path = Path(path)
        self.sdata = sdata

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    @classmethod
    def create(cls, path: str | Path, sample_id: str, *, overwrite: bool = False) -> "MechStore":
        path = Path(path)
        if path.suffix not in (".zarr", ""):
            raise ValueError(f"store path should end in .zarr, got {path.name!r}")
        if path.exists():
            if not is_zarr_store(path):
                raise ValueError(
                    f"refusing to write a store at {path}: the path already exists and is not a "
                    f"zarr store (creating one would delete whatever is there). Choose a fresh "
                    f"'<sample>.mscape.zarr' path."
                )
            if not overwrite:
                raise FileExistsError(f"{path} exists (pass overwrite=True)")
            shutil.rmtree(path)
        sdata = SpatialData(
            attrs={
                _MANIFEST_KEY: {
                    "schema_version": SCHEMA_VERSION,
                    "mechscape_version": __version__,
                    "sample_id": sample_id,
                    "provenance": {},
                }
            }
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        # MechScape projects are local filesystem stores, even when that
        # filesystem is mounted over SMB.  Consolidation is unnecessary here
        # and is unsafe on filesystems that create ``._.zattrs`` companions.
        sdata.write(path, overwrite=True, consolidate_metadata=False)
        remove_appledouble_files(path)
        return cls(path, sdata)

    @classmethod
    def open(cls, path: str | Path) -> "MechStore":
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"no store at {path}")
        if not is_zarr_store(path):
            hint = "it is a directory of raw files" if path.is_dir() else "it is not a directory"
            raise ValueError(
                f"{path} is not a mechscape store ({hint}). Point this at a "
                f"'<sample>.mscape.zarr' created by `mechscape run` / `mechscape migrate`."
            )
        return cls(path, SpatialData.read(path))

    def reload(self) -> None:
        self.sdata = SpatialData.read(self.path)

    # ------------------------------------------------------------------ #
    # manifest / provenance
    # ------------------------------------------------------------------ #
    @property
    def manifest(self) -> dict[str, Any]:
        return self.sdata.attrs.setdefault(_MANIFEST_KEY, {})

    @property
    def sample_id(self) -> str:
        return str(self.manifest.get("sample_id", self.path.stem))

    @property
    def qc_dir(self) -> Path:
        """``<store-stem>.qc/`` next to the zarr store (e.g. ``foo.mscape.qc/``)."""
        return self.path.with_name(self.path.stem + ".qc")

    def provenance(self) -> dict[str, Any]:
        """The full provenance history from the manifest, ``{op: [records]}``."""
        return dict(self.manifest.get("provenance", {}))

    def add_provenance(self, record: OpRecord, *, mirror_table: bool = True) -> None:
        """Append an op record and optionally mirror it into table ``uns``.

        AnnData's Zarr writer rejects nested dictionaries, so the table mirror
        uses a JSON string.  Root-manifest provenance is always persisted.
        """
        record_op(self.manifest, record)
        # ``write_metadata()`` first walks every element in the store in order to
        # rewrite transformations and channel names.  That becomes prohibitively
        # expensive for projects with many QI images on SMB, and provenance only
        # changes the root attrs.  Persist exactly those attrs here; element
        # writers already persist their own transformations/channel metadata.
        self.persist_attrs()
        if mirror_table and TABLE_KEY in self.sdata.tables:
            self.sdata.tables[TABLE_KEY].uns["mechscape_provenance"] = json.dumps(
                self.manifest["provenance"]
            )
            self._write_element(TABLE_KEY)

    def persist_attrs(self) -> None:
        """Persist only root attrs without consolidating filesystem metadata."""
        self.sdata.write_attrs()
        remove_appledouble_files(self.path, recursive=False)

    def persist_metadata(self, *, write_attrs: bool = True) -> None:
        """Persist transformations/channels without unsafe Zarr consolidation."""
        remove_appledouble_files(self.path, recursive=False)
        self.sdata.write_metadata(
            write_attrs=write_attrs,
            consolidate_metadata=False,
        )
        remove_appledouble_files(self.path, recursive=False)

    # ------------------------------------------------------------------ #
    # elements
    # ------------------------------------------------------------------ #
    def put_image(
        self,
        array: np.ndarray,
        *,
        um_per_pixel: float,
        origin_x_um: float,
        origin_y_um: float,
        scale_factors: Optional[list[int]] = None,
        name: str = IMAGE_KEY,
    ) -> None:
        """Store an image in the sample-surface ``stage_um`` compatibility frame."""
        arr = np.asarray(array)
        if arr.ndim == 2:
            data = arr[np.newaxis, ...]                 # (c=1, y, x)
        elif arr.ndim == 3:
            data = np.moveaxis(arr, -1, 0)              # (y, x, c) -> (c, y, x)
        else:
            raise ValueError(f"image must be 2-D or 3-D, got {arr.shape}")

        transform = pixel_to_stage_um(um_per_pixel, origin_x_um, origin_y_um)
        image = Image2DModel.parse(
            data,
            dims=("c", "y", "x"),
            transformations={COORD_STAGE_UM: transform},
            scale_factors=scale_factors or [2, 2, 2, 2],
            chunks=(min(3, data.shape[0]), 2048, 2048),
        )
        self.sdata.images[name] = image
        self._write_element(name)

    def put_qi_image(
        self,
        array: np.ndarray,
        *,
        name: str,
        transformation: Optional[BaseTransformation],
        local_coordinate_system: Optional[str] = None,
    ) -> None:
        """Store one compact multichannel QI image without resampling it."""
        data = np.asarray(array, dtype="float32")
        if data.ndim != 3:
            raise ValueError(f"QI image must be (c, y, x), got {data.shape}")
        if transformation is not None:
            transformations = {COORD_STAGE_UM: transformation}
        else:
            transformations = {local_coordinate_system or f"{name}_local": Identity()}
        image = Image2DModel.parse(
            data,
            dims=("c", "y", "x"),
            transformations=transformations,
            scale_factors=[2] if min(data.shape[1:]) >= 2 else None,
            chunks=(max(1, min(data.shape[0], 16)), data.shape[1], data.shape[2]),
        )
        self.sdata.images[name] = image
        self._write_element(name)

    def put_scan_image(
        self,
        array: np.ndarray,
        *,
        name: str,
        transformation: Optional[BaseTransformation],
        local_coordinate_system: Optional[str] = None,
    ) -> None:
        """Store one compact AFM scan raster with independently addressable channels."""
        self.put_qi_image(
            array,
            name=name,
            transformation=transformation,
            local_coordinate_system=local_coordinate_system,
        )

    def update_qi_image_transform(
        self,
        name: str,
        transformation: BaseTransformation,
    ) -> None:
        """Update one QI image transform without rewriting its pixel pyramid.

        SpatialData's public metadata writer validates by walking the entire
        Zarr hierarchy for every element.  Use its raster metadata primitive
        after resolving the already-known exact image group; this keeps a
        frame correction practical on SMB-backed projects.
        """
        if name not in self.sdata.images:
            raise KeyError(f"QI image element is unavailable: {name}")
        image = self.sdata.images[name]
        set_transformation(image, transformation, to_coordinate_system=COORD_STAGE_UM)

        from spatialdata._io._utils import overwrite_coordinate_transformations_raster
        from spatialdata.models._utils import get_axes_names

        transformations = get_transformation(image, get_all=True)
        _, _, element_group = self.sdata._get_groups_for_element(
            zarr_path=self.path,
            element_type="images",
            element_name=name,
        )
        overwrite_coordinate_transformations_raster(
            group=element_group,
            axes=get_axes_names(image),
            transformations=transformations,
        )
        remove_appledouble_files(self.path / self._element_group(name), recursive=False)

    def put_table(self, adata: AnnData, *, name: str = TABLE_KEY) -> None:
        """Store the mechanomics AnnData; ``obsm['spatial']`` must be in stage µm."""
        if "spatial" not in adata.obsm:
            raise ValueError("AnnData needs obsm['spatial'] (n_obs x 2) in stage micrometres")
        adata = adata.copy()
        _jsonify_uns(adata)
        adata.obs["region"] = SHAPES_KEY
        adata.obs["region"] = adata.obs["region"].astype("category")
        if "instance_id" not in adata.obs:
            adata.obs["instance_id"] = np.arange(adata.n_obs)
        table = TableModel.parse(
            adata, region=SHAPES_KEY, region_key="region", instance_key="instance_id"
        )
        self.sdata.tables[name] = table
        self._write_element(name)

    def put_modality_table(self, adata: AnnData, *, name: str) -> None:
        """Store a non-mechanomics table in its own (possibly uncalibrated) frame."""
        if name == TABLE_KEY or name in self.sdata.tables:
            raise ValueError(f"modality table already exists or is reserved: {name}")
        table = TableModel.parse(adata.copy())
        self.sdata.tables[name] = table
        self._write_element(name)

    def put_site_shapes(self, gdf, *, name: str = SHAPES_KEY) -> None:
        """Store niche footprints in the sample-surface ``stage_um`` frame."""
        shapes = ShapesModel.parse(gdf, transformations={COORD_STAGE_UM: Identity()})
        self.sdata.shapes[name] = shapes
        self._write_element(name)

    def put_qi_shapes(self, gdf) -> None:
        """Store placed QI footprints in the sample-surface frame."""
        shapes = ShapesModel.parse(gdf, transformations={COORD_STAGE_UM: Identity()})
        self.sdata.shapes[QI_SHAPES_KEY] = shapes
        self._write_element(QI_SHAPES_KEY)

    def put_scan_shapes(self, gdf) -> None:
        """Store acquisition-level scan boundaries in sample-surface coordinates."""
        shapes = ShapesModel.parse(gdf, transformations={COORD_STAGE_UM: Identity()})
        self.sdata.shapes[SCAN_SHAPES_KEY] = shapes
        self._write_element(SCAN_SHAPES_KEY)

    def delete_element(self, name: str) -> None:
        """Delete one exact SpatialData element, including its on-disk group."""
        group = self._element_group(name)
        collection_name = group.split("/", 1)[0]
        collection = getattr(self.sdata, collection_name, None)
        if collection is not None and name in collection:
            del collection[name]
        on_disk = self.path / group
        if not on_disk.exists():
            return
        try:
            self.sdata.delete_element_from_disk(name)
        except ValueError:
            import shutil

            if on_disk.is_dir() and not on_disk.is_symlink():
                shutil.rmtree(on_disk, ignore_errors=True)
            else:
                raise
        if on_disk.exists():
            raise RuntimeError(f"could not remove SpatialData element: {on_disk}")

    # ------------------------------------------------------------------ #
    # registration (stage 3)
    # ------------------------------------------------------------------ #
    def set_registered_transform(
        self,
        image_to_registered: BaseTransformation,
        *,
        table_to_registered: Optional[BaseTransformation] = None,
    ) -> None:
        """Attach the ``registered`` coordinate system to image and table."""
        set_transformation(
            self.sdata.images[IMAGE_KEY], image_to_registered, to_coordinate_system=COORD_REGISTERED
        )
        tbl_t = table_to_registered or Identity()
        for key in (SHAPES_KEY, SCAN_SHAPES_KEY):
            if key in self.sdata.shapes:
                set_transformation(
                    self.sdata.shapes[key], tbl_t, to_coordinate_system=COORD_REGISTERED
                )
        self._set_qi_registered_transforms(tbl_t)
        self._set_scan_registered_transforms(tbl_t)
        self._set_interpolation_registered_transforms(tbl_t)
        self.sdata.write_transformations()

    def ensure_qi_registered_transforms(self) -> None:
        """Attach registered transforms when QI is added after registration."""
        if "registration" not in self.manifest:
            return
        self._set_qi_registered_transforms(Identity())
        self.sdata.write_transformations()

    def ensure_scan_registered_transforms(self) -> None:
        """Attach registered transforms when general scans are imported later."""
        if "registration" not in self.manifest:
            return
        self._set_scan_registered_transforms(Identity())
        self.sdata.write_transformations()

    def ensure_interpolation_registered_transforms(self) -> None:
        """Attach registered transforms to Explore interpolation layers."""
        if "registration" not in self.manifest:
            return
        stage_to_registered: BaseTransformation = Identity()
        for shapes_key in (SCAN_SHAPES_KEY, SHAPES_KEY):
            if shapes_key not in self.sdata.shapes:
                continue
            try:
                stage_to_registered = get_transformation(
                    self.sdata.shapes[shapes_key],
                    to_coordinate_system=COORD_REGISTERED,
                )
                break
            except Exception:
                continue
        self._set_interpolation_registered_transforms(stage_to_registered)
        self.sdata.write_transformations()

    def _set_scan_registered_transforms(self, stage_to_registered: BaseTransformation) -> None:
        if SCAN_SHAPES_KEY in self.sdata.shapes:
            set_transformation(
                self.sdata.shapes[SCAN_SHAPES_KEY],
                stage_to_registered,
                to_coordinate_system=COORD_REGISTERED,
            )
        for acquisition in self.manifest.get("scan_catalog", {}).get("acquisitions", []):
            if not acquisition.get("positioned"):
                continue
            name = acquisition.get("element")
            if not name or name not in self.sdata.images:
                continue
            stage_transform = get_transformation(
                self.sdata.images[name], to_coordinate_system=COORD_STAGE_UM
            )
            set_transformation(
                self.sdata.images[name],
                Sequence([stage_transform, stage_to_registered]),
                to_coordinate_system=COORD_REGISTERED,
            )

    def _set_qi_registered_transforms(self, stage_to_registered: BaseTransformation) -> None:
        if QI_SHAPES_KEY in self.sdata.shapes:
            set_transformation(
                self.sdata.shapes[QI_SHAPES_KEY],
                stage_to_registered,
                to_coordinate_system=COORD_REGISTERED,
            )
        catalog = self.manifest.get("qi_catalog", {})
        for roi in catalog.get("rois", []):
            if not roi.get("positioned"):
                continue
            for source in roi.get("sources", {}).values():
                name = source.get("element") if isinstance(source, dict) else None
                if not name or name not in self.sdata.images:
                    continue
                stage_transform = get_transformation(
                    self.sdata.images[name], to_coordinate_system=COORD_STAGE_UM
                )
                set_transformation(
                    self.sdata.images[name],
                    Sequence([stage_transform, stage_to_registered]),
                    to_coordinate_system=COORD_REGISTERED,
                )

    def _set_interpolation_registered_transforms(
        self, stage_to_registered: BaseTransformation
    ) -> None:
        """Compose every derived interpolation raster into registered space."""
        catalog = self.manifest.get("interpolation_catalog", {})
        for layer in catalog.get("layers", []):
            name = layer.get("element")
            if not name or name not in self.sdata.images:
                continue
            stage_transform = get_transformation(
                self.sdata.images[name], to_coordinate_system=COORD_STAGE_UM
            )
            set_transformation(
                self.sdata.images[name],
                Sequence([stage_transform, stage_to_registered]),
                to_coordinate_system=COORD_REGISTERED,
            )

    # ------------------------------------------------------------------ #
    # internal
    # ------------------------------------------------------------------ #
    def _write_element(self, element_name: str) -> None:
        """Persist a single element in place (store is already disk-backed).

        spatialdata 0.5 refuses to overwrite an element it already has on disk
        (self-write guard, scverse/spatialdata#520); delete-then-write instead.
        A replacement element is already present in memory when this method is
        called, so SpatialData may no longer recognise the old on-disk element.
        In that specific case, remove only its resolved Zarr group before the
        normal ``write_element`` call.
        """
        element_group = self._element_group(element_name)
        on_disk = self.path / element_group
        if on_disk.exists():
            if on_disk.is_symlink() or not on_disk.is_dir():
                raise RuntimeError(f"refusing to replace non-directory Zarr element: {on_disk}")
            # Zarr/fsspec recursively enumerates AppleDouble companions while
            # deleting an element, and those files can disappear between its
            # scandir and unlink calls on SMB.  Remove this already-resolved,
            # exact element group at the filesystem boundary instead.  Retry
            # because metadata companions can be materialized asynchronously.
            for _attempt in range(3):
                remove_appledouble_files(on_disk)
                shutil.rmtree(on_disk, ignore_errors=True)
                if not on_disk.exists():
                    break
            if on_disk.exists():
                raise RuntimeError(f"could not remove existing Zarr element: {on_disk}")

        remove_appledouble_files(on_disk.parent, recursive=False)
        if element_name in self.sdata.tables:
            # SpatialData 0.5 creates ``tables/<name>`` before handing it to
            # AnnData.  AnnData immediately deletes that fresh group again,
            # which triggers the same AppleDouble deletion race.  Give the
            # table writer the collection group directly so it creates the
            # element once and never performs that redundant recursive delete.
            import zarr
            from spatialdata._io import write_table

            root_group = zarr.open_group(str(self.path), mode="a")
            tables_group = root_group.require_group("tables")
            write_table(
                table=self.sdata.tables[element_name],
                group=tables_group,
                name=element_name,
            )
        else:
            self.sdata.write_element(element_name, overwrite=False)
        # Clean only the element just written plus its collection metadata.
        # A whole-store walk after every QI image would become quadratic over
        # SMB and is unnecessary because consolidation is always disabled.
        remove_appledouble_files(on_disk)
        remove_appledouble_files(on_disk.parent, recursive=False)
        remove_appledouble_files(self.path, recursive=False)

    def _element_group(self, name: str) -> str:
        if name in self.sdata.images:
            return f"images/{name}"
        if name in self.sdata.tables:
            return f"tables/{name}"
        if name in self.sdata.shapes:
            return f"shapes/{name}"
        if name in self.sdata.points:
            return f"points/{name}"
        return name

    def __repr__(self) -> str:
        return (
            f"MechStore(path={self.path.name!r}, sample={self.sample_id!r}, "
            f"images={list(self.sdata.images)}, tables={list(self.sdata.tables)}, "
            f"shapes={list(self.sdata.shapes)})"
        )
