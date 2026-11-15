"""
Stage 2 — mechanomics layer generator.

Assembles ``sdata.tables["mech"]``: one row per AFM measurement site (niche),
one column per mechanical channel (validated vocabulary + canonical units),
``obsm["spatial"]`` = map centres in sample-surface micrometres (shared
``stage_um`` compatibility frame with the tissue image), frequency sweeps in
``obsm``, provenance + QC.

Channel values come from the ``mechscape._backends.afm_microrheology`` ``*_processed/*.tsv`` output
by default; ``cfg.run_fitting`` runs the fitting pipeline inline where a TSV is
missing.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from anndata import AnnData

from mechscape.io.hashing import combined_hash, hash_config, hash_path
from mechscape.models.channels import CHANNEL_VOCAB
from mechscape.models.provenance import OpRecord
from mechscape.io.jpk import JpkFile, enumerate_jpk_files, find_processed_dir, find_processed_tsv, read_jpk_meta
from mechscape.io.processed_tsv import ProcessedResult, read_processed_tsv
from mechscape.io.qi import is_qi_acquisition_path
from mechscape.io.store import IMAGE_KEY, TABLE_KEY, MechStore
from mechscape.models.config import BuildLayerConfig
from mechscape.application.processing.qc import build_layer_report

OP_VERSION = "0.2.0"
OP_NAME = "build_layer"


def build_layer(
    store: MechStore,
    cfg: BuildLayerConfig,
    *,
    force: bool = False,
    qc: bool = True,
) -> dict:
    """Run stage 2 against ``store``.  Returns metrics; honours the content-hash cache."""
    processed_dir = cfg.processed_dir or find_processed_dir(cfg.base_dir)
    jpk_paths = [
        path for path in enumerate_jpk_files(cfg.base_dir)
        if not is_qi_acquisition_path(path, cfg.qi_folder)
    ]
    if not jpk_paths:
        raise ValueError(f"no JPK files under {cfg.base_dir}")
    processed_paths = [find_processed_tsv(path, processed_dir) for path in jpk_paths]

    # Fingerprint only the inputs consumed by this stage.  The project store is
    # commonly located below ``base_dir``; hashing the whole directory made the
    # cache self-invalidating after every write and forced multi-gigabyte Zarr
    # trees (plus unrelated images) to be walked on network/external volumes.
    chash = combined_hash(
        OP_VERSION,
        hash_config(cfg),
        _source_hash([*jpk_paths, *(path for path in processed_paths if path is not None)]),
    )
    prior = _last_run(store)
    if prior and prior.get("content_hash") == chash and TABLE_KEY in store.sdata.tables and not force:
        return {**prior.get("metrics", {}), "skipped": True}

    sites: list[JpkFile] = []
    results: list[Optional[ProcessedResult]] = []
    n_fitted = 0
    for p, tsv in zip(jpk_paths, processed_paths):
        meta = read_jpk_meta(p)
        if not meta.has_position:
            warnings.warn(f"{p.name}: no stage position in metadata; skipped")
            continue
        res: Optional[ProcessedResult] = None
        if tsv is not None:
            res = read_processed_tsv(tsv, aggregate=cfg.aggregate)
        elif cfg.run_fitting and meta.kind == "force-map":
            res = _run_fitting(p)
            n_fitted += 1
        sites.append(meta)
        results.append(res)

    if not sites:
        raise ValueError("no JPK files with a usable stage position")

    adata = _assemble(sites, results, cfg)
    store.put_table(adata)
    store.put_site_shapes(_site_shapes(adata))

    metrics = {
        "n_sites": int(adata.n_obs),
        "n_channels": int(adata.n_vars),
        "channels": list(adata.var_names),
        "n_sites_with_values": int((~np.isnan(np.asarray(adata.X)).all(axis=1)).sum()),
        "n_sites_fitted_inline": n_fitted,
        "processed_dir": str(processed_dir) if processed_dir else None,
        "sweep_frequencies_hz": adata.uns.get("freq_sweep_hz", []),
    }

    if qc:
        thumb, extent = _tissue_thumb(store)
        qc_path = build_layer_report(store.sample_id, adata, thumb, store.qc_dir, extent)
        metrics["qc_report"] = str(qc_path)

    store.add_provenance(
        OpRecord(
            op=OP_NAME,
            op_version=OP_VERSION,
            params=cfg.model_dump(mode="json"),
            inputs={
                "base_dir": str(cfg.base_dir),
                "n_jpk_files": len(jpk_paths),
                "processed_dir": str(processed_dir) if processed_dir else None,
            },
            outputs={"table": TABLE_KEY, "n_sites": int(adata.n_obs)},
            metrics=metrics,
            content_hash=chash,
        )
    )
    return metrics


def _source_hash(paths: list[Path]) -> str:
    """Fingerprint the concrete JPK/TSV inputs without walking their parent trees."""
    parts = [f"{path.resolve()}:{hash_path(path)}" for path in sorted(set(paths))]
    return combined_hash(*parts)


# --------------------------------------------------------------------------- #
def _assemble(sites: list[JpkFile], results: list[Optional[ProcessedResult]],
              cfg: BuildLayerConfig) -> AnnData:
    # channel set: every canonical channel that appears in any result
    channel_names: list[str] = []
    for r in results:
        if r:
            for name in r.scalars:
                if name not in channel_names:
                    channel_names.append(name)
    if not channel_names:
        channel_names = ["young_modulus"]  # declare at least one

    var = pd.DataFrame(
        {
            "quantity": [CHANNEL_VOCAB[c].quantity if c in CHANNEL_VOCAB else c for c in channel_names],
            "unit": [CHANNEL_VOCAB[c].canonical_unit if c in CHANNEL_VOCAB else "" for c in channel_names],
            "source": [CHANNEL_VOCAB[c].default_source if c in CHANNEL_VOCAB else "derived" for c in channel_names],
        },
        index=pd.Index(channel_names, name="channel"),
    )

    n = len(sites)
    X = np.full((n, len(channel_names)), np.nan, dtype="float32")
    for i, r in enumerate(results):
        if not r:
            continue
        for j, name in enumerate(channel_names):
            if name in r.scalars:
                X[i, j] = r.scalars[name]

    obs = pd.DataFrame(
        {
            "niche_id": [f"{i + 1:03d}" for i in range(n)],
            "label": [cfg.label_map.get(f"{i + 1:03d}", "unknown") for i in range(n)],
            "source_file": [s.path.name for s in sites],
            "file_type": [s.kind for s in sites],
            "timestamp": [s.timestamp for s in sites],
            "area_width_um": [s.scan_w_um for s in sites],
            "area_height_um": [s.scan_h_um for s in sites],
            "grid_px_x": [s.grid_x for s in sites],
            "grid_px_y": [s.grid_y for s in sites],
            "n_curves": [results[i].n_curves if results[i] else 0 for i in range(n)],
            "has_values": [bool(results[i] and results[i].scalars) for i in range(n)],
        }
    )
    obs.index = obs["niche_id"].astype(str)

    adata = AnnData(X=X, obs=obs, var=var)
    adata.obsm["spatial"] = np.array([[s.stage_x_um, s.stage_y_um] for s in sites], dtype=float)
    adata.uns["coordinate_frame"] = "sample-surface"

    _attach_sweeps(adata, results)

    if cfg.keep_raw_curves:
        warnings.warn("keep_raw_curves is not implemented yet; raw curves not stored")

    adata.uns["mechscape_stage"] = "build_layer"
    return adata


def _attach_sweeps(adata: AnnData, results: list[Optional[ProcessedResult]]) -> None:
    """Put frequency sweeps into obsm on a common frequency grid (NaN-padded)."""
    freqs: set[float] = set()
    for r in results:
        if r is not None and not r.sweep.empty:
            freqs.update(round(f, 3) for f in r.sweep["frequency"])
    if not freqs:
        return
    grid = sorted(freqs)
    idx = {f: k for k, f in enumerate(grid)}
    n = adata.n_obs
    blocks = {q: np.full((n, len(grid)), np.nan, dtype="float32")
              for q in ("storage_modulus", "loss_modulus", "loss_tangent", "young_modulus")}
    for i, r in enumerate(results):
        if r is None or r.sweep.empty:
            continue
        for _, row in r.sweep.iterrows():
            k = idx.get(round(row["frequency"], 3))
            if k is None:
                continue
            for q in blocks:
                if q in row and np.isfinite(row[q]):
                    blocks[q][i, k] = row[q]
    for q, arr in blocks.items():
        adata.obsm[f"freq_sweep_{q}"] = arr
    adata.uns["freq_sweep_hz"] = [float(f) for f in grid]


def _site_shapes(adata: AnnData):
    import geopandas as gpd
    from shapely.geometry import Point, box

    geoms = []
    for (x, y), w, h in zip(
        adata.obsm["spatial"],
        adata.obs["area_width_um"].fillna(0).to_numpy(),
        adata.obs["area_height_um"].fillna(0).to_numpy(),
    ):
        if w and h:
            geoms.append(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        else:
            geoms.append(Point(x, y).buffer(25.0))
    return gpd.GeoDataFrame({"geometry": geoms, "niche_id": adata.obs["niche_id"].values})


def _tissue_thumb(store: MechStore):
    """Coarsest tissue-image level as an ``(H, W, 3)`` array + its stage-µm extent."""
    if IMAGE_KEY not in store.sdata.images:
        return None, None
    img = store.sdata.images[IMAGE_KEY]
    arr = img
    if hasattr(img, "keys"):  # multiscale DataTree -> coarsest scale
        node = img[list(img.keys())[-1]]
        arr = node["image"] if hasattr(node, "__getitem__") else node
    data = np.asarray(getattr(arr, "data", arr))
    if data.ndim == 3:  # (c, y, x) -> (y, x, c)
        data = np.moveaxis(data, 0, -1)

    su = store.manifest.get("stage_um", {})
    b = su.get("canvas_bounds_um")
    if b:
        extent = (b["min_x"], b["max_x"], b["max_y"], b["min_y"])  # origin='upper'
    elif su:
        ox, oy = su["origin_x_um"], su["origin_y_um"]
        # full-res span from um_per_pixel * full-res pixel count
        try:
            fh, fw = np.asarray(img["scale0"]["image"].shape)[-2:]
        except Exception:
            fh, fw = data.shape[:2]
        upp = su["um_per_pixel"]
        extent = (ox, ox + fw * upp, oy + fh * upp, oy)
    else:
        extent = None
    return data, extent


def _run_fitting(force_map_path: Path):
    from mechscape._paths import ensure_tools_on_path

    from mechscape._backends.afm_microrheology import ForceMapPipeline, PipelineConfig  # noqa: F401

    from mechscape.io.processed_tsv import read_processed_tsv

    pipe = ForceMapPipeline(PipelineConfig(save_tsv=True))
    pipe.run(str(force_map_path), output_dir=str(force_map_path.parent))
    stem = force_map_path.stem
    tsv = next(force_map_path.parent.glob(f"{stem}_processed/*.tsv"), None)
    return read_processed_tsv(tsv) if tsv else None


def _last_run(store: MechStore) -> Optional[dict]:
    runs = store.provenance().get(OP_NAME, [])
    return runs[-1] if runs else None
