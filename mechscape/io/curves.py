"""Mechanomics curve inspection and non-destructive re-fitting helpers."""

from __future__ import annotations

import json
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from mechscape._paths import ensure_tools_on_path
from mechscape.io.workspace import load_workspace
from mechscape.server.contracts import CurveBundle, CurveSeries, FitRequest, FitRun


def _site_row(store, site_id: str):
    adata = store.sdata.tables["mech"]
    ids = adata.obs["niche_id"].astype(str)
    matches = np.flatnonzero(ids.to_numpy() == str(site_id))
    if not len(matches):
        raise KeyError(f"no measurement site {site_id!r}")
    return adata, int(matches[0]), adata.obs.iloc[int(matches[0])]


def _resolve_source(store, row) -> Path | None:
    raw = row.get("source_file") or row.get("source_tsv") or ""
    source = Path(str(raw)) if raw else None
    if source and source.exists() and source.suffix.startswith(".jpk"):
        return source
    if source:
        snapshot_raw = store.path.parent / "raw" / source.name
        if snapshot_raw.exists() and snapshot_raw.suffix.startswith(".jpk"):
            return snapshot_raw
        base_dirs: list[Path] = []
        config = store.manifest.get("_pipeline_config", {}).get("build_layer") or {}
        scan_config = store.manifest.get("_pipeline_config", {}).get("import_scans") or {}
        if scan_config.get("base_dir"):
            base_dirs.append(Path(scan_config["base_dir"]))
        if config.get("base_dir"):
            base_dirs.append(Path(config["base_dir"]))
        for run in reversed(store.provenance().get("build_layer", [])):
            base = run.get("params", {}).get("base_dir") or run.get("inputs", {}).get("base_dir")
            if base and Path(base) not in base_dirs:
                base_dirs.append(Path(base))
        # Projects and their raw-data folder are often renamed or moved
        # together (for example when an SMB collection is reorganized).  The
        # persisted import base can then be stale even though the acquisition
        # still lives beside the project store.  Always include the current
        # project parent as a relocation root instead of considering it only
        # when no historical base was recorded.
        project_parent = store.path.parent
        if project_parent not in base_dirs:
            base_dirs.append(project_parent)

        # An extracted snapshot lives in a temporary directory, so its current
        # project parent cannot help locate compact-snapshot links.  New
        # snapshots record the store they were exported from in the adjacent
        # snapshot manifest.  Treat that original project parent as another
        # relocation root while leaving older snapshots backward-compatible.
        snapshot_manifest = store.path.parent / "snapshot.json"
        if snapshot_manifest.is_file():
            try:
                snapshot_meta = json.loads(snapshot_manifest.read_text())
                source_store = Path(str(snapshot_meta.get("source_store", "")))
                snapshot_parent = source_store.parent
                if (
                    source_store.name.endswith(".mscape.zarr")
                    and snapshot_parent != snapshot_parent.parent
                    and snapshot_parent not in base_dirs
                ):
                    base_dirs.append(snapshot_parent)
            except (OSError, TypeError, ValueError):
                pass

        for base_dir in base_dirs:
            direct = base_dir / source.name
            if direct.exists() and direct.suffix.startswith(".jpk"):
                return direct
            candidates = list(base_dir.glob(f"**/{source.stem}.jpk-*"))
            if candidates:
                return candidates[0]
    return None


@lru_cache(maxsize=2)
def _load_jpk(path: str, modified_ns: int):
    del modified_ns
    ensure_tools_on_path()
    from afm_microrheology.io import JPKForceMapLoader

    return JPKForceMapLoader().load(path)


def _decimate(values: np.ndarray | None, limit: int = 1200) -> list[float]:
    if values is None:
        return []
    array = np.asarray(values, dtype=float)
    if len(array) > limit:
        indices = np.linspace(0, len(array) - 1, limit).astype(int)
        array = array[indices]
    return [float(item) if np.isfinite(item) else 0.0 for item in array]


def _sweeps(adata, row_index: int) -> tuple[list[float], dict[str, list[float | None]]]:
    import json

    raw_layers = adata.uns.get("frequency_layers", {})
    if isinstance(raw_layers, str):
        try:
            raw_layers = json.loads(raw_layers)
        except (TypeError, ValueError):
            raw_layers = {}
    if isinstance(raw_layers, dict) and raw_layers:
        pairs = sorted((float(frequency), str(layer)) for frequency, layer in raw_layers.items())
        quantities: dict[str, list[float | None]] = {}
        for quantity in ("young_modulus", "storage_modulus", "loss_modulus", "loss_tangent"):
            if quantity not in adata.var_names:
                continue
            column = int(adata.var_names.get_loc(quantity))
            values = []
            for _frequency, layer in pairs:
                value = float(np.asarray(adata.layers[layer][row_index, column]))
                values.append(value if np.isfinite(value) else None)
            quantities[quantity] = values
        return [frequency for frequency, _layer in pairs], quantities
    frequencies = [float(item) for item in adata.uns.get("freq_sweep_hz", [])]
    values: dict[str, list[float | None]] = {}
    for quantity in ("young_modulus", "storage_modulus", "loss_modulus", "loss_tangent"):
        key = f"freq_sweep_{quantity}"
        if key not in adata.obsm:
            continue
        row = np.asarray(adata.obsm[key][row_index], dtype=float)
        values[quantity] = [float(item) if np.isfinite(item) else None for item in row]
    return frequencies, values


def curve_bundle(store, site_id: str, curve_index: int | None = None, *, include_preprocessing=True) -> CurveBundle:
    adata, row_index, row = _site_row(store, site_id)
    if curve_index is None:
        curve_index = int(row.get("curve_index", 0))
    frequencies, sweeps = _sweeps(adata, row_index)
    workspace = load_workspace(store.path)
    fits = [item for item in workspace.fits if item.site_id == str(site_id)]
    source = _resolve_source(store, row)
    from mechscape.preprocess.curve_workflow import managed_curve_path, normalized_curve
    managed = managed_curve_path(store, row.get("source_file", ""), curve_index)
    if source is None and managed is None:
        return CurveBundle(
            site_id=str(site_id),
            source_file=str(row.get("source_file") or row.get("source_tsv") or ""),
            curve_index=curve_index,
            frequency_hz=frequencies,
            sweeps=sweeps,
            fits=fits,
            message="Raw acquisition is not available; derived frequency sweeps remain inspectable.",
        )

    if managed is not None:
        metadata, curve = normalized_curve(managed, curve_index)
        curves = [curve]
        available_indexes = sorted({int(path.stem) for path in managed.parent.iterdir() if path.stem.isdigit()})
    else:
        metadata, curves = _load_jpk(str(source), source.stat().st_mtime_ns)
        available_indexes = [curve.curve_index for curve in curves]
    if not curves:
        raise ValueError(f"no curves found in {source.name}")
    curve = curves[0] if managed is not None else next((item for item in curves if item.curve_index == curve_index), None)
    if curve is None:
        raise ValueError("The requested curve index was not acquired")
    preprocessing = {}
    active_run = store.manifest.get("active_preprocess_run")
    if include_preprocessing and active_run and active_run != "original":
        import json
        from mechscape.preprocess.recipes import PreprocessRecipe
        from mechscape.preprocess.curve_engine import run_curve
        run_path = store.path / "preprocessing/runs" / active_run / "run.json"
        if run_path.exists():
            record = json.loads(run_path.read_text())
            preprocessing = {"run_id": active_run, "recipe_name": record["recipe"]["name"],
                             "result": run_curve(PreprocessRecipe.model_validate(record["recipe"]), metadata, curve, preview=True)}
    calibrated = metadata.spring_constant > 0 and metadata.deflection_sensitivity > 0
    series: list[CurveSeries] = []
    for index, segment in enumerate(curve.segments):
        response = None if segment.vdeflection is None else (
            segment.vdeflection * metadata.spring_constant if calibrated else segment.vdeflection
        )
        y_label = "Force (nN)" if calibrated else "Vertical deflection (V)"
        y_scale = 1e9 if calibrated else 1.0
        if segment.segment_type in ("extend", "retract") and segment.height is not None:
            series.append(CurveSeries(
                name=f"{segment.segment_type} {index + 1}",
                x_label="Height (µm)",
                y_label=y_label,
                x=[value * 1e6 for value in _decimate(segment.height)],
                y=[value * y_scale for value in _decimate(response)],
            ))
        elif segment.time is not None:
            label = segment.segment_type
            if segment.segment_type == "pause":
                label = {"constant_force": "Constant-force pause (creep)", "constant_height": "Constant-height pause (relaxation)"}.get(segment.control_mode, "Pause (control mode unknown)")
            if segment.modulation_frequency:
                label = f"{label} {segment.modulation_frequency:g} Hz"
            series.append(CurveSeries(
                name=f"{label} {index + 1}",
                x_label="Time (s)",
                y_label=y_label,
                x=_decimate(segment.time),
                y=[value * y_scale for value in _decimate(response)],
            ))
    return CurveBundle(
        site_id=str(site_id),
        source_file=str(source or row.get("source_file", "")),
        curve_index=curve_index,
        available_curves=len(available_indexes),
        available_curve_indices=available_indexes,
        calibration={
            "spring_constant_n_m": float(metadata.spring_constant),
            "deflection_sensitivity_m_v": float(metadata.deflection_sensitivity),
        },
        series=series,
        frequency_hz=frequencies,
        sweeps=sweeps,
        fits=fits,
        preprocessing=preprocessing,
        message=(
            "Cantilever calibration is absent from this acquisition. Raw traces are shown as "
            "vertical deflection; enter the measured spring constant and deflection sensitivity "
            "before re-fitting."
            if not calibrated else ""
        ),
    )


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(item) for item in value]
    if isinstance(value, np.ndarray):
        return _clean(value.tolist())
    if isinstance(value, (np.floating, float)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    return value


def refit_site(store, request: FitRequest) -> FitRun:
    _, _, row = _site_row(store, request.site_id)
    source = _resolve_source(store, row)
    if source is None:
        raise ValueError("the raw JPK acquisition is required for re-fitting")
    ensure_tools_on_path()
    from afm_microrheology import ForceMapPipeline, PipelineConfig

    metadata, _ = _load_jpk(str(source), source.stat().st_mtime_ns)
    spring_constant = request.spring_constant or metadata.spring_constant
    deflection_sensitivity = request.deflection_sensitivity or metadata.deflection_sensitivity
    if spring_constant <= 0 or deflection_sensitivity <= 0:
        raise ValueError(
            "positive spring_constant and deflection_sensitivity are required because the raw "
            "acquisition does not contain a complete cantilever calibration"
        )

    config = PipelineConfig(
        spring_constant=spring_constant,
        deflection_sensitivity=deflection_sensitivity,
        tip_geometry=request.tip_geometry,
        tip_param=request.tip_param,
        poisson_ratio=request.poisson_ratio,
        baseline_method=request.baseline_method,
        baseline_fraction=request.baseline_fraction,
        cp_method=request.cp_method,
        cp_n_sigma=request.cp_n_sigma,
        creep_model=request.creep_model,
        phase_offset_deg=request.phase_offset_deg,
        save_tsv=False,
    )
    results = ForceMapPipeline(config).run(str(source))
    if not results:
        raise ValueError(f"no curves could be fitted in {source.name}")
    result = next((item for item in results if item.curve_index == request.curve_index), None)
    if result is None:
        raise ValueError("The requested curve index was not acquired or could not be fitted")
    elastic = asdict(result.elastic) if result.elastic is not None else {}
    pauses = [
        {
            "model": fit.fit.model_name,
            "success": fit.fit.success,
            "params": fit.fit.params,
            "r_squared": fit.fit.r_squared,
            "residual_rms": fit.residual_rms,
            "decay_time_s": fit.decay_time_s,
        }
        for fit in result.pause_fits
    ]
    frequencies = [asdict(item) for item in result.freq_results]
    return FitRun(
        site_id=request.site_id,
        curve_index=request.curve_index,
        config=request.model_dump(),
        metrics=_clean({
            "elastic": elastic,
            "pause_fits": pauses,
            "frequency_results": frequencies,
            "adhesion_n": result.adhesion_N,
            "baseline_slope_n_m": result.baseline_slope_Nm,
        }),
        source_file=str(source),
    )
