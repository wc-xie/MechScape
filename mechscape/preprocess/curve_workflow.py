"""Read-only previews, bounded curve ingestion, checkpointed runs and activation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import numpy as np

from mechscape._paths import ensure_tools_on_path
from mechscape.preprocess.curve_engine import ENGINE_VERSION, clean, run_curve, trace
from mechscape.preprocess.recipes import PreprocessRecipe, recipe_issues


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temp.open("w", encoding="utf-8") as handle:
            json.dump(clean(payload), handle, allow_nan=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def remove_generated_tree(path):
    def onerror(function, filename, error):
        # macOS removes AppleDouble sidecars together with their primary files.
        if not isinstance(error[1], FileNotFoundError):
            raise error[1]
    shutil.rmtree(path, onerror=onerror)


def iter_curves(path):
    ensure_tools_on_path()
    from afm_microrheology.io import JPKForceMapLoader

    loader = JPKForceMapLoader()
    with ZipFile(path) as archive:
        metadata = loader._parse_metadata(archive, str(path))
        names = set(archive.namelist())
        indexes = sorted({int(name.split("/")[1]) for name in names if name.startswith("index/") and name.endswith("/header.properties") and name.count("/") == 2})
        for index in indexes:
            try:
                curve = loader._load_curve(archive, index, metadata, names)
            except (ValueError, KeyError, ArithmeticError) as exc:
                from afm_microrheology.io import ForceCurveData
                curve = ForceCurveData(curve_index=index, position_index=index, x_pos=0, y_pos=0)
                curve.parse_error = str(exc)
            if curve is not None:
                yield metadata, curve


def selected_acquisitions(source, selected_ids=()):
    from mechscape.io.scans import discover_scan_collections

    discovery = discover_scan_collections(source)
    unknown = set(selected_ids) - {item.id for item in discovery.collections}
    if unknown:
        raise ValueError("Selected scan collections no longer exist")
    acquisitions = [item for collection in discovery.collections if not selected_ids or collection.id in selected_ids for item in collection.acquisitions]
    if not acquisitions:
        raise ValueError("No acquisitions selected")
    return acquisitions


def acquisition_curve_count(acquisition, store=None):
    if acquisition.raw_path.exists():
        with ZipFile(acquisition.raw_path) as archive:
            return sum(name.startswith("index/") and name.endswith("/header.properties") and name.count("/") == 2 for name in archive.namelist())
    retained = next((item for item in store.manifest.get("preprocess_raw_sources", []) if item["path"] == str(acquisition.raw_path)), None) if store else None
    if retained:
        folder = store.path / "preprocessing/raw" / retained["sha256"]
        return len({path.stem for path in folder.iterdir() if path.stem.isdigit()})
    return 0


def project_acquisitions(store, selected_ids):
    from types import SimpleNamespace
    return [SimpleNamespace(id=a["id"], raw_path=Path(a["raw_path"]), grid_x=a["grid"]["x"], grid_y=a["grid"]["y"])
            for a in store.manifest.get("scan_catalog", {}).get("acquisitions", []) if not selected_ids or a["collection_id"] in selected_ids]


def preview_recipe(source, recipe, selected_ids=(), acquisition_id="", curve_index=None, store=None):
    try:
        acquisitions = selected_acquisitions(source, selected_ids)
    except (ValueError, FileNotFoundError):
        acquisitions = project_acquisitions(store, selected_ids) if store is not None else []
        if not acquisitions:
            raise
    all_acquisitions = acquisitions
    if acquisition_id:
        acquisitions = [item for item in acquisitions if item.id == acquisition_id]
        if not acquisitions:
            raise ValueError("Unknown acquisition")
    chosen = sorted(set([0, len(acquisitions) // 2, len(acquisitions) - 1])) if not acquisition_id else [0]
    issues = recipe_issues(recipe)
    examples = []
    for index in chosen:
        acquisition = acquisitions[index]
        if acquisition.raw_path.exists():
            curves = iter_curves(acquisition.raw_path)
        else:
            retained = next((item for item in store.manifest.get("preprocess_raw_sources", []) if item["path"] == str(acquisition.raw_path)), None)
            if retained is None:
                raise ValueError(f"Raw source is missing: {acquisition.raw_path}")
            folder = store.path / "preprocessing/raw" / retained["sha256"]
            curves = (normalized_curve(path, int(path.stem)) for path in sorted(folder.iterdir()) if path.stem.isdigit())
        item = next(((meta, curve) for meta, curve in curves if curve_index is None or curve.curve_index == curve_index), None)
        if item is None:
            raise ValueError("Requested curve was not found")
        metadata, curve = item
        if issues:
            result = {"curve_index": curve.curve_index, "status": "blocked", "nodes": [{"node_id": "source", "label": "Raw curves", "status": "done", "metrics": {}, "plots": [trace(f"{s.segment_type} {s.segment_id}", s.time, s.vdeflection, y_unit="m" if metadata.deflection_sensitivity > 0 else "V") for s in curve.segments if s.time is not None and s.vdeflection is not None]}], "qc": issues}
        else:
            result = run_curve(recipe, metadata, curve, preview=True)
        ordinal = {}
        segments = []
        selected_segments = set()
        for s in curve.segments:
            ordinal[s.segment_type] = ordinal.get(s.segment_type, 0) + 1
            mode = getattr(s, "control_mode", "unknown")
            segments.append({"id": s.segment_id, "style": s.segment_type, "ordinal": ordinal[s.segment_type] - 1,
                             "frequency_hz": s.modulation_frequency, "samples": s.num_points, "control_mode": mode,
                             "control_type": getattr(s, "control_type", ""), "pause_option": getattr(s, "pause_option", "")})
            if any(n.segment == s.segment_type and (n.ordinal is None or n.ordinal == ordinal[s.segment_type] - 1) and
                   (not n.parameters.get("pause_mode") or n.parameters["pause_mode"] == mode or
                    (mode == "unknown" and n.parameters.get("allow_unknown_mode"))) for n in recipe.nodes):
                selected_segments.add(s.segment_id)
        examples.append({"acquisition_id": acquisition.id, "source_name": acquisition.raw_path.name, "result": result,
                         "calibration": {"spring_constant": metadata.spring_constant, "deflection_sensitivity": metadata.deflection_sensitivity},
                         "segments": segments, "unselected_segments": [s.segment_id for s in curve.segments if s.segment_id not in selected_segments]})
    raw_bytes = sum(item.raw_path.stat().st_size for item in all_acquisitions if item.raw_path.exists())
    return {"recipe_hash": recipe.fingerprint(), "blockers": issues, "examples": examples,
            "n_acquisitions": len(all_acquisitions), "n_curves": sum(acquisition_curve_count(item, store) for item in all_acquisitions),
            "n_grid_sites": sum(item.grid_x * item.grid_y for item in all_acquisitions),
            "source_bytes": raw_bytes, "estimated_managed_bytes": raw_bytes * 4,
            "acquisitions": [{"id": item.id, "name": item.raw_path.name} for item in all_acquisitions]}


def _write_normalized(directory, metadata, curves):
    """Concatenate variable-length segment traces with offsets and curve indexes."""
    import zarr

    temp = directory.with_name(f".{directory.name}.tmp-{uuid4().hex}")
    # ZIP-backed Zarr avoids allocation-block amplification on external volumes.
    packed = directory.with_suffix(".zip")
    zip_temp = packed.with_name(f".{packed.name}.tmp-{uuid4().hex}")
    try:
        root = zarr.open_group(str(temp), mode="w")
        info = asdict(metadata)
        info.pop("channel_conversions", None)
        root.attrs["metadata"] = clean(info)
        descriptors, offsets, curve_ids = [], [0], []
        arrays = {"time": [], "height": [], "deflection": []}
        for curve in curves:
            for segment in curve.segments:
                if segment.time is None or segment.height is None or segment.vdeflection is None:
                    continue
                descriptors.append({key: value for key, value in asdict(segment).items() if key not in {"time", "height", "vdeflection", "channels"}})
                for key, values in [("time", segment.time), ("height", segment.height), ("deflection", segment.vdeflection)]:
                    arrays[key].append(values)
                offsets.append(offsets[-1] + len(segment.time))
                curve_ids.append(curve.curve_index)
        root.attrs["segments"] = clean(descriptors)
        root.attrs["curves"] = [{"curve_index": c.curve_index, "position_index": c.position_index, "x_pos": c.x_pos, "y_pos": c.y_pos,
                                 "parse_error": getattr(c, "parse_error", None)} for c in curves]
        for key, values in arrays.items():
            data = np.concatenate(values) if values else np.array([], dtype=float)
            root.create_dataset(key, data=data, shape=data.shape, chunks=(min(max(len(data), 1), 65536),), overwrite=True)
        for key, data in [("offsets", np.array(offsets, dtype="int64")), ("site_index", np.array(curve_ids, dtype="int64"))]:
            root.create_dataset(key, data=data, shape=data.shape, overwrite=True)
        with zarr.ZipStore(str(zip_temp), mode="w") as destination:
            zarr.copy_store(root.store, destination)
        if not packed.exists():
            zip_temp.replace(packed)
    finally:
        zip_temp.unlink(missing_ok=True)
        if temp.exists():
            remove_generated_tree(temp)


def normalized_curve(directory, curve_index):
    import zarr
    ensure_tools_on_path()
    from afm_microrheology.io import FileMetadata, ForceCurveData, SegmentData

    directory = Path(directory)
    packed = directory if directory.suffix == ".zip" else directory.with_suffix(".zip")
    backing = zarr.ZipStore(str(packed), mode="r") if packed.exists() else zarr.DirectoryStore(str(directory))
    try:
        root = zarr.open_group(backing, mode="r")
        metadata = FileMetadata(**dict(root.attrs["metadata"]))
        info = next((dict(item) for item in root.attrs["curves"] if item["curve_index"] == curve_index), None)
        if info is None:
            raise ValueError("Normalized curve is not available")
        parse_error = info.pop("parse_error", None)
        curve = ForceCurveData(**info)
        if parse_error:
            curve.parse_error = parse_error
        protocol_path = packed.parent / "protocol.json"
        protocol = json.loads(protocol_path.read_text()).get(str(curve_index), {}) if protocol_path.is_file() else {}
        for index in np.flatnonzero(np.asarray(root["site_index"]) == curve_index):
            segment = SegmentData(**root.attrs["segments"][int(index)])
            if segment.control_mode == "unknown":
                for key in ("control_mode", "control_type", "pause_option"):
                    if key in protocol.get(str(segment.segment_id), {}):
                        setattr(segment, key, protocol[str(segment.segment_id)][key])
            start, end = int(root["offsets"][index]), int(root["offsets"][index + 1])
            segment.time = np.asarray(root["time"][start:end])
            segment.height = np.asarray(root["height"][start:end])
            segment.vdeflection = np.asarray(root["deflection"][start:end])
            curve.segments.append(segment)
        return metadata, curve
    finally:
        backing.close()


def managed_curve_path(store, source_file, curve_index):
    for item in store.manifest.get("preprocess_raw_sources", []):
        if item["path"] == str(source_file):
            path = store.path / "preprocessing" / "raw" / item["sha256"] / str(curve_index)
            if path.with_suffix(".zip").is_file():
                return path.with_suffix(".zip")
            if path.is_dir():
                return path
    return None


def _sites_with_values(table):
    available = np.isfinite(table.X).any(axis=1)
    for values in table.layers.values():
        available |= np.isfinite(values).any(axis=1)
    return available


def run_batch(store, source, recipe, selected_ids=(), *, retention="linked", cancelled=lambda: False,
              progress=lambda **kw: None, retry_run=None, reuse_completed=False):
    issues = recipe_issues(recipe)
    if issues:
        raise ValueError("; ".join(issues))
    root = store.path / "preprocessing"
    try:
        acquisitions = selected_acquisitions(source, selected_ids)
    except (ValueError, FileNotFoundError):
        acquisitions = project_acquisitions(store, selected_ids)
        if not acquisitions:
            raise
    retained = {item["path"]: item for item in store.manifest.get("preprocess_raw_sources", [])}
    missing = [str(a.raw_path) for a in acquisitions if not a.raw_path.exists() and str(a.raw_path) not in retained]
    if missing:
        raise ValueError(f"Raw sources are missing; reconnect the linked files: {missing[0]}")
    sources = [{"id": a.id, "path": str(a.raw_path), "sha256": sha256(a.raw_path) if a.raw_path.exists() else retained[str(a.raw_path)]["sha256"]} for a in acquisitions]
    required = sum(a.raw_path.stat().st_size * 4 for a in acquisitions if a.raw_path.exists()) if retention == "managed" else 0
    if shutil.disk_usage(store.path).free < required + 64 * 1024 * 1024:
        raise ValueError("Insufficient free disk space for curve storage and result checkpoints")
    identity = hashlib.sha256(json.dumps({"recipe": recipe.fingerprint(), "sources": sources, "retention": retention}, sort_keys=True).encode()).hexdigest()
    prior = []
    for path in (root / "runs").glob("*/run.json"):
        item = json.loads(path.read_text())
        if reuse_completed and item["identity"] == identity and item["status"] == "done":
            return item
        if item["identity"] == identity and item["status"] in {"running", "cancelled", "failed"}:
            prior.append((path, item))
    if prior and not retry_run:
        path, record = sorted(prior, key=lambda pair: pair[0].stat().st_mtime)[-1]
        directory = path.parent
    else:
        run_id = uuid4().hex[:16]
        directory = root / "runs" / run_id
        record = {"id": run_id, "identity": identity, "recipe": recipe.model_dump(), "engine_version": recipe.engine_version,
                  "runtime_engine_version": ENGINE_VERSION,
                  "retention": retention, "sources": sources, "status": "running", "completed": 0, "failed": 0}
        from mechscape.server.contracts import utc_now
        import platform
        record.update(created_at=utc_now(), python_version=platform.python_version(), numpy_version=np.__version__)
        atomic_json(root / "recipes" / f"{recipe.fingerprint()}.json", recipe.model_dump())
        if retry_run:
            old = root / "runs" / retry_run
            if not old.is_dir():
                raise ValueError("Retry run not found")
            previous = json.loads((old / "run.json").read_text())
            if previous["identity"] != identity:
                raise ValueError("Retry requires the same recipe and unchanged sources")
            for file in (old / "curves").glob("*.json"):
                if file.name.startswith("._"):
                    continue
                data = json.loads(file.read_text())
                if data["status"] == "done":
                    atomic_json(directory / "curves" / file.name, data)
            record["parent_run"] = retry_run
    record["status"] = "running"
    record.pop("error", None)
    atomic_json(directory / "run.json", record)
    total = sum(acquisition_curve_count(a, store) for a in acquisitions)
    record.update(total=total, missing_grid_sites=max(0, sum(a.grid_x * a.grid_y for a in acquisitions) - total))
    completed, failed, review_required = 0, 0, 0
    try:
        for acquisition, origin in zip(acquisitions, sources):
            if cancelled():
                raise InterruptedError("Batch cancelled")
            if shutil.disk_usage(store.path).free < 64 * 1024 * 1024:
                raise ValueError("Free disk space fell below the checkpoint reserve; free space and resume")
            raw_directory = root / "raw" / origin["sha256"]
            protocol_path = raw_directory / "protocol.json"
            protocols = json.loads(protocol_path.read_text()) if protocol_path.is_file() else {}
            # Ingest one curve at a time, keeping memory independent of map size.
            curves = (iter_curves(acquisition.raw_path) if acquisition.raw_path.exists() else
                      (normalized_curve(path, int(path.stem)) for path in sorted(raw_directory.iterdir()) if path.stem.isdigit()))
            for metadata, curve in curves:
                if cancelled():
                    raise InterruptedError("Batch cancelled")
                target = directory / "curves" / f"{acquisition.id}-{curve.curve_index}.json"
                if target.exists():
                    result = json.loads(target.read_text())
                else:
                    result = run_curve(recipe, metadata, curve, cancelled=cancelled)
                    result.update(acquisition_id=acquisition.id, source_file=str(acquisition.raw_path), source_hash=origin["sha256"])
                    atomic_json(target, result)
                if retention == "managed":
                    normalized = raw_directory / str(curve.curve_index)
                    normalized.parent.mkdir(parents=True, exist_ok=True)
                    if not normalized.exists() and not normalized.with_suffix(".zip").exists():
                        _write_normalized(normalized, metadata, [curve])
                    protocol = {str(s.segment_id): {"control_mode": s.control_mode, "control_type": s.control_type, "pause_option": s.pause_option}
                                for s in curve.segments if s.segment_type == "pause" and s.control_mode != "unknown"}
                    if protocol and protocols.get(str(curve.curve_index)) != protocol:
                        # Enrich legacy shards without rewriting their calibrated traces.
                        protocols[str(curve.curve_index)] = protocol
                        atomic_json(protocol_path, protocols)
                completed += 1
                failed += result["status"] != "done"
                review_required += result.get("qc_status") == "review_required"
                record.update(completed=completed, failed=failed)
                if recipe.engine_version in {"1.2.0", "1.3.0"}:
                    record["review_required"] = review_required
                atomic_json(directory / "run.json", record)
                progress(current=completed, total=total, failed=failed, review_required=review_required,
                         run_id=record["id"], acquisition=acquisition.id)
        record["status"] = "done"
    except InterruptedError:
        record["status"] = "cancelled"
    except Exception as exc:
        record.update(status="failed", error=str(exc))
        raise
    finally:
        atomic_json(directory / "run.json", record)
    return record


def list_runs(store):
    return [json.loads(path.read_text()) for path in sorted((store.path / "preprocessing" / "runs").glob("*/run.json"))]


def activate_run(store, run_id):
    """Project writes happen after a completed run; positions and annotations survive."""
    from anndata import AnnData, read_h5ad
    import pandas as pd

    if run_id != "original" and not __import__("re").fullmatch(r"[a-f0-9]{16}", run_id):
        raise ValueError("Invalid run ID")
    root = store.path / "preprocessing"
    original = root / "original.h5ad"
    current = store.sdata.tables["mech"]
    if not original.exists():
        current.write_h5ad(original)
        atomic_json(root / "original_scan_catalog.json", store.manifest.get("scan_catalog", {}))
    base = read_h5ad(original)
    if run_id == "original":
        by_id = {str(value): i for i, value in enumerate(base.obs["niche_id"])}
        indexes = [by_id[str(value)] for value in current.obs["niche_id"]]
        restored = base[indexes].copy()
        restored.obs = current.obs.copy()
        restored.obsm = {key: value.copy() for key, value in current.obsm.items()}
        restored.obs["active_preprocess_run"] = "original"
        restored.obs["has_values"] = _sites_with_values(restored)
        restored.obs["preprocess_qc"] = ""
        restored.uns.pop("spatialdata_attrs", None)
        store.put_table(restored)
        store.manifest["scan_catalog"] = json.loads((root / "original_scan_catalog.json").read_text())
        store.manifest["active_preprocess_run"] = "original"
        store.persist_attrs()
        from mechscape.preprocess.features import clear_active_set
        clear_active_set(store)
        return {"run_id": "original"}
    directory = root / "runs" / run_id
    record = json.loads((directory / "run.json").read_text())
    if record["status"] != "done":
        raise ValueError("Only a completed run can be activated")
    results = [json.loads(path.read_text()) for path in sorted((directory / "curves").glob("*.json")) if not path.name.startswith("._")]
    static, dynamic = {}, {}
    for result in results:
        key = (result["acquisition_id"], result["curve_index"])
        static[key] = {}
        for node in result["nodes"]:
            if node["status"] != "done":
                continue
            metrics = node["metrics"]
            if metrics.get("fit_valid") is False:
                continue
            for channel in ("young_modulus", "adhesion"):
                if channel in metrics:
                    static[key][channel] = metrics[channel]
            for metric in metrics.values():
                if isinstance(metric, dict) and "frequency_hz" in metric:
                    dynamic.setdefault(float(metric["frequency_hz"]), {})[key] = metric
    names = list(base.var_names)
    for name in sorted({name for values in static.values() for name in values} | {"storage_modulus", "loss_modulus", "loss_tangent"}):
        if name not in names:
            names.append(name)
    var = base.var.reindex(names).copy()
    for column in var.columns:
        if var[column].dtype.kind == "O" or isinstance(var[column].dtype, pd.CategoricalDtype):
            var[column] = var[column].astype(object).where(var[column].notna(), "").astype(str)
    var["quantity"] = [name.replace("_", " ").title() for name in names]
    var["unit"] = ["" if name == "loss_tangent" else "N" if name == "adhesion" else str(var.loc[name].get("unit", "Pa")) if name not in {"young_modulus", "storage_modulus", "loss_modulus"} else "Pa" for name in names]
    var["frequency_dependent"] = [name in {"young_modulus", "storage_modulus", "loss_modulus", "loss_tangent"} for name in names]
    values = np.full((current.n_obs, len(names)), np.nan, dtype="float32")
    base_indexes = {str(value): i for i, value in enumerate(base.obs["niche_id"])}
    for i, niche in enumerate(current.obs["niche_id"].astype(str)):
        if niche in base_indexes:
            values[i, :base.n_vars] = np.asarray(base.X[base_indexes[niche]]).reshape(-1)
    output = AnnData(X=values, obs=current.obs.copy(), var=var, obsm={key: value.copy() for key, value in current.obsm.items()}, uns=dict(base.uns))
    lookup = {(str(row.get("acquisition_id", "")), int(row.get("curve_index", 0))): i for i, (_, row) in enumerate(output.obs.iterrows())}
    for key, quantities in static.items():
        if key in lookup:
            for name in ("young_modulus", "adhesion"):
                if name in names:
                    output.X[lookup[key], names.index(name)] = np.nan
            for name, value in quantities.items():
                output.X[lookup[key], names.index(name)] = value if value is not None else np.nan
    base_layers = base.uns.get("frequency_layers", {})
    if isinstance(base_layers, str):
        base_layers = json.loads(base_layers)
    frequency_layers = dict(base_layers)
    for frequency, layer in base_layers.items():
        layer_values = np.full(output.shape, np.nan, dtype="float32")
        for i, niche in enumerate(current.obs["niche_id"].astype(str)):
            if niche in base_indexes:
                layer_values[i, :base.n_vars] = np.asarray(base.layers[layer][base_indexes[niche]]).reshape(-1)
        output.layers[layer] = layer_values
    if record.get("engine_version", record["recipe"].get("engine_version")) in {"1.2.0", "1.3.0"}:
        # Missing/rejected new fits must not inherit imported values under a new run ID.
        processed_rows = [lookup[key] for key in static if key in lookup]
        dynamic_columns = [names.index(name) for name in ("young_modulus", "storage_modulus", "loss_modulus", "loss_tangent") if name in names]
        for layer in base_layers.values():
            output.layers[layer][np.ix_(processed_rows, dynamic_columns)] = np.nan
    for frequency, sites in dynamic.items():
        layer = f"freq_{frequency:g}".replace(".", "_")
        existing = next((name for f, name in frequency_layers.items() if abs(float(f) - frequency) <= 1e-6), None)
        data = output.layers[existing].copy() if existing else np.full(output.shape, np.nan, dtype="float32")
        for key, quantities in sites.items():
            if key in lookup:
                for name in ("young_modulus", "storage_modulus", "loss_modulus", "loss_tangent"):
                    value = quantities.get(name)
                    data[lookup[key], names.index(name)] = value if value is not None else np.nan
        output.layers[layer] = data
        frequency_layers = {f: name for f, name in frequency_layers.items() if abs(float(f) - frequency) > 1e-6}
        frequency_layers[str(frequency)] = layer
    output.uns["frequency_layers"] = json.dumps(frequency_layers)
    output.obs["has_values"] = _sites_with_values(output)
    output.obs["active_preprocess_run"] = run_id
    by_key = {(r["acquisition_id"], r["curve_index"]): r for r in results}
    processed_acquisitions = {item["id"] for item in record["sources"]}
    output.obs["preprocess_qc"] = ["; ".join(by_key.get((str(row.get("acquisition_id", "")), int(row.get("curve_index", 0))), {}).get("qc", ["Raw curve was not acquired"] if str(row.get("acquisition_id", "")) in processed_acquisitions else [])) for _, row in output.obs.iterrows()]
    output.uns.pop("spatialdata_attrs", None)
    # Validate serialization before replacing the active SpatialData table.
    validation_file = root / f".activation-{uuid4().hex}.h5ad"
    try:
        output.write_h5ad(validation_file)
    finally:
        validation_file.unlink(missing_ok=True)
    store.put_table(output)
    catalog = json.loads((root / "original_scan_catalog.json").read_text())
    catalog["channel_specs"] = [{"quantity": name, "label": name.replace("_", " ").title(), "unit": str(var.loc[name, "unit"]),
        "frequency_dependent": bool(var.loc[name, "frequency_dependent"]), "frequencies_hz": sorted(float(f) for f in frequency_layers) if bool(var.loc[name, "frequency_dependent"]) else []} for name in names]
    catalog["frequencies_hz"] = sorted(float(f) for f in frequency_layers)
    for acquisition in catalog.get("acquisitions", []):
        selected = output.obs["acquisition_id"].astype(str).to_numpy() == acquisition["id"]
        if not selected.any():
            continue
        channels = []
        for column, name in enumerate(names):
            if np.isfinite(output.X[selected, column]).any():
                channels.append({"key": name, "quantity": name, "frequency_hz": None, "label": name.replace("_", " ").title(), "unit": str(var.loc[name, "unit"]), "preprocess": True})
            for frequency, layer in frequency_layers.items():
                if np.isfinite(output.layers[layer][selected, column]).any():
                    channels.append({"key": f"{name}@{frequency}Hz", "quantity": name, "frequency_hz": float(frequency), "label": name.replace("_", " ").title(), "unit": str(var.loc[name, "unit"]), "preprocess": True})
        acquisition["channels"] = channels
        acquisition["processed"] = bool(channels)
        acquisition["default_quantity"] = "young_modulus" if any(c["quantity"] == "young_modulus" for c in channels) else channels[0]["quantity"] if channels else "empty"
    for collection in catalog.get("collections", []):
        scans = [a for a in catalog.get("acquisitions", []) if a["collection_id"] == collection["id"]]
        channels = [c for a in scans for c in a["channels"]]
        collection["channels"] = sorted({c["quantity"] for c in channels if c["frequency_hz"] is None})
        collection["dynamic_channels"] = sorted({c["quantity"] for c in channels if c["frequency_hz"] is not None})
        collection["frequencies_hz"] = sorted({c["frequency_hz"] for c in channels if c["frequency_hz"] is not None})
        collection["n_processed"] = sum(a["processed"] for a in scans)
    store.manifest["scan_catalog"] = catalog
    store.manifest["active_preprocess_run"] = run_id
    if record["retention"] == "managed":
        retained = {item["path"]: item for item in store.manifest.get("preprocess_raw_sources", [])}
        retained.update({item["path"]: item for item in record["sources"]})
        store.manifest["preprocess_raw_sources"] = list(retained.values())
    from mechscape.core.provenance import OpRecord
    store.add_provenance(OpRecord(op="preprocess", op_version=record["engine_version"] if "engine_version" in record else record["recipe"]["engine_version"], params={"recipe_hash": PreprocessRecipe.model_validate(record["recipe"]).fingerprint(), "run_id": run_id},
        inputs={"sources": record["sources"]}, outputs={"active_run": run_id}, metrics={"completed": record["completed"], "failed": record["failed"]}, content_hash=record["identity"]), mirror_table=False)
    from mechscape.preprocess.features import clear_active_set
    clear_active_set(store)
    return {"run_id": run_id, "n_sites_with_values": int(output.obs["has_values"].sum()), "channels": names}
