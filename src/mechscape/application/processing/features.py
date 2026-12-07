"""Immutable parameter publication and one resolver for scientific consumers."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import numpy as np

from mechscape.models.project import MechanicalFeature, MechanicalFeatureSet, utc_now

QUALITY = ("not_applicable", "missing", "not_assessed", "accepted", "review_required", "failed")
_LOCKS: dict[str, threading.RLock] = {}
_LOCK_GUARD = threading.Lock()
_ID = re.compile(r"^[a-f0-9]{16}$")


def project_lock(store):
    with _LOCK_GUARD:
        return _LOCKS.setdefault(str(store.path.resolve()), threading.RLock())


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False, default=str).encode()).hexdigest()


def _root(store):
    return store.path / "preprocessing" / "features"


def _checked_id(value):
    if not _ID.fullmatch(value):
        raise ValueError("Invalid parameter-set or run ID")
    return value


def active_pointer(store):
    path = _root(store) / "active.json"
    return json.loads(path.read_text()) if path.exists() else {"id": None, "revision": 0}


def project_revision(store):
    table = store.sdata.tables.get("mech")
    digest = hashlib.sha256(json.dumps(active_pointer(store), sort_keys=True).encode())
    digest.update(str(store.manifest.get("active_preprocess_run", "original")).encode())
    if table is not None:
        digest.update(json.dumps(table.obs["niche_id"].astype(str).tolist()).encode())
        digest.update(np.asarray(table.obsm.get("spatial", []), dtype="float64").tobytes())
    return digest.hexdigest()


def activate_set(store, set_id, expected_revision=None):
    from mechscape.application.processing.curve_workflow import atomic_json

    with project_lock(store):
        if expected_revision and expected_revision != project_revision(store):
            raise ValueError("Project changed; review the parameter set again")
        if set_id is not None:
            load_set(store, set_id)
        pointer = active_pointer(store)
        atomic_json(_root(store) / "active.json", {"id": set_id, "revision": pointer["revision"] + 1})
        return {"active_set_id": set_id, "revision": project_revision(store)}


def clear_active_set(store):
    if (_root(store) / "active.json").exists():
        activate_set(store, None)


def list_sets(store):
    result = []
    for path in sorted(_root(store).glob("*/set.json")):
        if _ID.fullmatch(path.parent.name):
            result.append(MechanicalFeatureSet.model_validate_json(path.read_text()).model_dump())
    return {"sets": result, "active_set_id": active_pointer(store)["id"], "revision": project_revision(store)}


def _feature(quantity, label, unit, family, node, metric, *, model="", mode="", occurrence=0,
             frequency=None, role="measurement"):
    context = {"parameters": node.get("parameters", {}), "segment": node.get("segment"),
               "ordinal": node.get("ordinal"), "operation": node.get("operation")}
    identity = {"quantity": quantity, "node": node["id"], "context": context,
                "model": model, "mode": mode, "occurrence": occurrence, "frequency": frequency}
    return MechanicalFeature(id=f"{quantity}.{_hash(identity)[:12]}", quantity_id=quantity,
        label=label, family=family, unit=unit, role=role, node_id=node["id"], metric=metric,
        model=model, control_mode=mode, occurrence=occurrence, frequency_hz=frequency, context=context).model_dump()


def _scalar_specs(node):
    operation = node["operation"]
    if operation in {"elasticity", "joint_elasticity"}:
        return [("elastic.young_modulus", "Young modulus", "Pa", "Elastic response", "young_modulus", "measurement"),
                ("quality.elastic.residual", "Elastic residual RMS", "N", "Fit quality", "residual_rms_n", "diagnostic")]
    if operation == "adhesion":
        return [("adhesion.retract_magnitude", "Retract adhesion", "N", "Adhesion", "adhesion", "measurement"),
                ("quality.adhesion.minimum_force", "Retract force minimum", "N", "Fit quality", "minimum_force_n", "diagnostic")]
    if operation == "baseline":
        return [("context.baseline.offset", "Baseline offset", "N", "Acquisition and calibration", "baseline_offset_n", "context"),
                ("context.baseline.tilt", "Baseline tilt", "N/m", "Acquisition and calibration", "baseline_slope_n_m", "context")]
    if operation == "contact":
        return [("context.contact.height", "Detected contact height", "m", "Acquisition and calibration", "contact_point_m", "context")]
    return []


def _pause_specs(node, response, occurrence):
    parameters = node["parameters"]
    mode = response.get("control_mode", parameters.get("pause_mode", ""))
    channel = response.get("response_channel", parameters.get("channel", ""))
    unit = response.get("unit", "m" if channel == "height" else "N")
    if unit not in {"m", "N"}:
        raise ValueError("Pause response has an unsupported unit")
    if (mode == "constant_force" and unit != "m") or (mode == "constant_height" and unit != "N"):
        raise ValueError("Pause response unit conflicts with its control mode")
    family = "Creep" if mode == "constant_force" else "Relaxation" if mode == "constant_height" else "Unclassified pause"
    prefix = family.lower().replace(" ", "_")
    model = response.get("fit_model", parameters.get("fit_model", "single_exponential"))
    specs = {
        "single_exponential": [("tau", "Response time", "s", "time_constant_s" if "time_constant_s" in response else "decay_time_s"),
                               ("amplitude", "Response amplitude", unit, "amplitude")],
        "double_exponential": [("tau_fast", "Fast time", "s", "tau_fast_s"), ("tau_slow", "Slow time", "s", "tau_slow_s"),
                               ("amplitude_fast", "Fast amplitude", unit, "amplitude_fast"), ("amplitude_slow", "Slow amplitude", unit, "amplitude_slow")],
        "stretched_exponential": [("tau_characteristic", "Characteristic time", "s", "time_constant_s"),
                                  ("beta", "Beta", "1", "beta"), ("amplitude", "Response amplitude", unit, "amplitude")],
        "power_law": [("alpha", "Alpha", "1", "alpha"), ("amplitude", "Response amplitude", unit, "amplitude")],
    }.get(model)
    if specs is None:
        raise ValueError(f"Unknown saved pause model: {model}")
    output = [_feature(f"mechanomics.{prefix}.{model}.{suffix}", f"{family} {label.lower()}", units, family,
                       node, metric, model=model, mode=mode, occurrence=occurrence,
                       role="diagnostic" if not mode else "measurement") for suffix, label, units, metric in specs]
    for suffix, label, units, metric in [("baseline", "Response baseline", unit, "baseline"),
                                        ("residual", "Residual RMS", unit, "residual_rms"),
                                        ("r_squared", "R-squared", "1", "r_squared"),
                                        ("snr", "Response SNR", "1", "signal_snr")]:
        if metric in response or metric in {"baseline", "residual_rms"}:
            output.append(_feature(f"mechanomics.quality.{prefix}.{model}.{suffix}", f"{family} {label.lower()}", units,
                                   "Fit quality", node, metric, model=model, mode=mode, occurrence=occurrence, role="diagnostic"))
    return output


def _node_features(node, record):
    for suffix, label, unit, family, metric, role in _scalar_specs(node):
        yield _feature(f"mechanomics.{suffix}", label, unit, family, node, metric, role=role), "", record.get("metrics", {})
    if node["operation"] == "exponential":
        responses = [(key, value) for key, value in record.get("metrics", {}).items()
                     if key.startswith("pause_") and isinstance(value, dict)]
        responses.sort(key=lambda item: int(item[0].split("_")[-1]))
        for occurrence, (key, response) in enumerate(responses or [("", {})]):
            for feature in _pause_specs(node, response, occurrence):
                yield feature, key, response
    if node["operation"] == "modulation":
        for key, metrics in record.get("metrics", {}).items():
            if not isinstance(metrics, dict) or "frequency_hz" not in metrics:
                continue
            frequency = float(metrics["frequency_hz"])
            if not np.isfinite(frequency) or frequency <= 0:
                raise ValueError("Invalid modulation frequency")
            for suffix, label, unit, metric in [
                ("complex_modulus_magnitude", "Complex modulus magnitude", "Pa", "young_modulus"),
                ("storage_modulus", "Storage modulus", "Pa", "storage_modulus"),
                ("loss_modulus", "Loss modulus", "Pa", "loss_modulus"),
                ("loss_tangent", "Loss tangent", "1", "loss_tangent"),
                ("phase_difference", "Phase difference", "degree", "phase_delta_deg")]:
                yield _feature(f"mechanomics.dynamic.{suffix}", f"{label} · {frequency:g} Hz", unit,
                               "Dynamic response", node, metric, frequency=frequency), key, metrics


def _quality(record, metrics):
    if record.get("status") in {"failed", "skipped"}:
        return 5
    if metrics.get("fit_valid") is False or metrics.get("fit_warnings"):
        return 4
    if metrics.get("fit_valid") is True:
        return 3
    return 2


def extract_features(store, run_id, *, cancelled=lambda: False, progress=lambda **kw: None):
    from mechscape.models.recipes import PreprocessRecipe

    table = store.sdata.tables.get("mech")
    if table is None:
        raise ValueError("This project has no mechanical observations")
    directory = store.path / "preprocessing" / "runs" / _checked_id(run_id)
    run = json.loads((directory / "run.json").read_text())
    if run["status"] != "done":
        raise ValueError("Only a completed run can publish parameters")
    recipe = PreprocessRecipe.model_validate(run["recipe"])
    nodes = {node.id: node.model_dump() for node in recipe.nodes}
    ids = table.obs["niche_id"].astype(str).tolist()
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate niche IDs")
    lookup = {(str(row.get("acquisition_id", "")), int(row.get("curve_index", 0))): index
              for index, (_, row) in enumerate(table.obs.iterrows())}
    columns, rows, source_hashes, row_files = {}, {}, {}, [""] * len(ids)
    paths = sorted(path for path in (directory / "curves").glob("*.json") if not path.name.startswith("._"))
    for number, path in enumerate(paths):
        if cancelled():
            raise InterruptedError("Parameter publication cancelled")
        raw = path.read_bytes()
        source_hashes[path.name] = hashlib.sha256(raw).hexdigest()
        result = json.loads(raw)
        row = lookup.get((str(result["acquisition_id"]), int(result["curve_index"])))
        if row is None:
            continue
        if row_files[row]:
            raise ValueError("Multiple saved results reference the same acquired curve")
        row_files[row] = path.name
        records = {record["node_id"]: record for record in result["nodes"]}
        for node_id, node in nodes.items():
            record = records.get(node_id, {"status": "skipped", "metrics": {}})
            for feature, key, metrics in _node_features(node, record):
                columns[feature["id"]] = feature
                value = metrics.get(feature["metric"])
                valid = isinstance(value, (int, float)) and not isinstance(value, bool) and np.isfinite(value)
                quality = _quality(record, metrics)
                if not valid and quality not in {4, 5}:
                    quality = 1
                rows[row, feature["id"]] = (float(value) if valid else np.nan, quality, key)
        if number % 50 == 0:
            progress(current=number + 1, total=len(paths))
    features = sorted(columns.values(), key=lambda item: (item["family"], item["label"], item["id"]))
    if not features:
        raise ValueError("No declared mechanical parameters in this run")
    values = np.full((len(ids), len(features)), np.nan, dtype="float64")
    quality = np.zeros(values.shape, dtype="uint8")
    keys = np.full(values.shape, "", dtype="<U128")
    for column, feature in enumerate(features):
        for row in range(len(ids)):
            value = rows.get((row, feature["id"]))
            if value is not None:
                values[row, column], quality[row, column], keys[row, column] = value
        feature["coverage"] = {state: int((quality[:, column] == code).sum()) for code, state in enumerate(QUALITY)}
        feature["coverage"]["finite"] = int(np.isfinite(values[:, column]).sum())
        feature["coverage"]["applicable"] = int((quality[:, column] != 0).sum())
        if "collection_id" in table.obs:
            feature["collection_ids"] = sorted(set(table.obs.loc[quality[:, column] != 0, "collection_id"].astype(str)))
    metadata = {"run_id": run_id, "recipe_hash": recipe.fingerprint(), "engine_version": recipe.engine_version,
                "features": features, "source_hashes": source_hashes, "ids": ids, "row_files": row_files}
    digest = hashlib.sha256(json.dumps(metadata, sort_keys=True, allow_nan=False).encode())
    digest.update(values.tobytes()); digest.update(quality.tobytes()); digest.update(keys.tobytes())
    return metadata, values, quality, keys, digest.hexdigest()


def preview_features(store, run_id):
    metadata, _, _, _, digest = extract_features(store, run_id)
    return {"run_id": run_id, "features": metadata["features"], "content_hash": digest,
            "revision": project_revision(store), "n_sites": len(metadata["ids"])}


def publish_set(store, run_id, *, name="", feature_ids=None, expected_revision=None,
                preview_hash="", activate=True, cancelled=lambda: False, progress=lambda **kw: None):
    import zarr
    from mechscape.application.processing.curve_workflow import atomic_json

    revision = project_revision(store)
    if expected_revision and expected_revision != revision:
        raise ValueError("Project changed; review parameters again")
    metadata, values, quality, keys, digest = extract_features(store, run_id, cancelled=cancelled, progress=progress)
    if preview_hash and preview_hash != digest:
        raise ValueError("Saved results changed; review parameters again")
    if feature_ids is not None:
        unknown = set(feature_ids) - {item["id"] for item in metadata["features"]}
        if unknown or not feature_ids:
            raise ValueError("Select valid parameters to publish")
        indexes = [i for i, item in enumerate(metadata["features"]) if item["id"] in feature_ids]
        metadata["features"] = [metadata["features"][i] for i in indexes]
        values, quality, keys = values[:, indexes], quality[:, indexes], keys[:, indexes]
    set_id = uuid4().hex[:16]
    root = _root(store)
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < values.nbytes + quality.nbytes + keys.nbytes + 4_000_000:
        raise ValueError("Insufficient disk space for parameter publication")
    staging = root / f".staging-{set_id}"
    staging.mkdir()
    try:
        group = zarr.group(store=zarr.MemoryStore())
        for key, data in {"values": values, "quality": quality, "metric_keys": keys}.items():
            group.create_dataset(key, data=data, shape=data.shape, chunks=(min(max(len(values), 1), 4096), 1))
        with zarr.ZipStore(str(staging / "values.zarr.zip"), mode="w") as destination:
            zarr.copy_store(group.store, destination)
        payload_hash = hashlib.sha256((staging / "values.zarr.zip").read_bytes()).hexdigest()
        record = MechanicalFeatureSet(id=set_id, name=name.strip() or f"Workflow {run_id[:6]}",
            content_hash="pending",
            run_id=run_id, recipe_hash=metadata["recipe_hash"], engine_version=metadata["engine_version"],
            n_sites=len(metadata["ids"]), features=metadata["features"], source_hashes=metadata["source_hashes"])
        record.content_hash = _hash({"manifest": record.model_dump(exclude={"content_hash", "created_at", "name", "id"}),
                                    "payload": payload_hash, "extraction": digest})
        atomic_json(staging / "index.json", {"ids": metadata["ids"], "row_files": metadata["row_files"], "payload_hash": payload_hash,
                                             "extraction_hash": digest})
        atomic_json(staging / "set.json", record.model_dump())
        with zarr.ZipStore(str(staging / "values.zarr.zip"), mode="r") as backing:
            reopened = zarr.open_group(backing, mode="r")
            np.testing.assert_array_equal(reopened["values"][:], values)
        with project_lock(store):
            if cancelled():
                raise InterruptedError("Parameter publication cancelled")
            if project_revision(store) != revision:
                raise ValueError("Project changed during publication; review again")
            staging.replace(root / set_id)
            if activate:
                activate_set(store, set_id, revision)
        return record.model_dump()
    finally:
        if staging.exists():
            shutil.rmtree(staging)


@lru_cache(maxsize=12)
def _load_payload(path, modified, size, manifest_payload, index_payload):
    import zarr
    record = MechanicalFeatureSet.model_validate_json(manifest_payload).model_dump()
    index = json.loads(index_payload)
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != index["payload_hash"]:
        raise ValueError("Parameter payload is corrupt")
    expected_hash = _hash({"manifest": {key: value for key, value in record.items() if key not in {"content_hash", "created_at", "name", "id"}},
                           "payload": index["payload_hash"], "extraction": index["extraction_hash"]})
    if expected_hash != record["content_hash"]:
        raise ValueError("Parameter-set hash is corrupt")
    with zarr.ZipStore(path, mode="r") as backing:
        group = zarr.open_group(backing, mode="r")
        arrays = [group[name][:] for name in ("values", "quality", "metric_keys")]
    expected = (record["n_sites"], len(record["features"]))
    if any(array.shape != expected for array in arrays) or len(index["ids"]) != expected[0]:
        raise ValueError("Invalid parameter payload dimensions")
    return record, index, *arrays


def load_set(store, set_id=None):
    set_id = set_id or active_pointer(store)["id"]
    if set_id is None:
        return None
    path = _root(store) / _checked_id(set_id) / "values.zarr.zip"
    stat = path.stat()
    # Metadata is small; key the cached arrays by its contents. Coarse filesystem
    # timestamps can stay unchanged when an atomic replacement edits a manifest.
    return _load_payload(str(path), stat.st_mtime_ns, stat.st_size,
                         (path.parent / "set.json").read_bytes(), (path.parent / "index.json").read_bytes())


def parameter_table(store, set_id=None):
    """Join saved values by ID; never mutate geometry or the imported table."""
    from anndata import AnnData
    import pandas as pd

    base = store.sdata.tables["mech"]
    payload = load_set(store, set_id)
    if payload is None:
        return base
    record, index, saved, quality, _ = payload
    by_id = {value: i for i, value in enumerate(index["ids"])}
    indexes = [by_id.get(str(value), -1) for value in base.obs["niche_id"]]
    added = np.full((base.n_obs, len(record["features"])), np.nan)
    assessed = np.zeros(added.shape, dtype="uint8")
    for row, source in enumerate(indexes):
        if source >= 0:
            added[row], assessed[row] = saved[source], quality[source]
    variables = pd.DataFrame([{ "quantity": item["label"], "unit": item["unit"], "source": "parameter_set",
                              "frequency_dependent": False} for item in record["features"]],
                             index=[item["id"] for item in record["features"]])
    output = AnnData(X=np.column_stack([np.asarray(base.X), added]), obs=base.obs.copy(),
        var=pd.concat([base.var, variables]), obsm={key: value.copy() for key, value in base.obsm.items()}, uns=dict(base.uns))
    if "frequency_dependent" in output.var:
        output.var["frequency_dependent"] = output.var["frequency_dependent"].fillna(False).astype(bool)
    for name, layer in base.layers.items():
        output.layers[name] = np.column_stack([np.asarray(layer), np.full(added.shape, np.nan)])
    output.uns["mechanical_feature_set"] = record
    output.uns["mechanical_feature_quality"] = assessed
    return output


def feature_catalog(store, catalog):
    payload = load_set(store)
    if payload is None:
        return catalog
    output = deepcopy(catalog)
    record, index, values, quality, _ = payload
    for collection in output.get("collections", []):
        collection["channels"] = list(collection.get("channels", [])) + [
            item["id"] for item in record["features"] if collection["id"] in item["collection_ids"]]
    by_id = {value: i for i, value in enumerate(index["ids"])}
    table = store.sdata.tables["mech"]
    for acquisition in output.get("acquisitions", []):
        site_ids = table.obs.loc[table.obs["acquisition_id"].astype(str) == acquisition["id"], "niche_id"].astype(str)
        rows = [by_id[value] for value in site_ids if value in by_id]
        acquisition["channels"] = list(acquisition.get("channels", [])) + [
            {"quantity": feature["id"], "key": feature["id"], "label": feature["label"], "unit": feature["unit"],
             "frequency_hz": None, "preprocess": True, "parameter_set": record["id"]}
            for col, feature in enumerate(record["features"]) if rows and (quality[rows, col] != 0).any()]
    output["channel_specs"] = list(output.get("channel_specs", [])) + [
        {"quantity": item["id"], "label": item["label"], "unit": item["unit"], "frequency_dependent": False,
         "frequencies_hz": []} for item in record["features"]]
    return output


def feature_detail(store, site_id, feature_id, set_id=None):
    record, index, values, quality, keys = load_set(store, set_id) or (None,) * 5
    if record is None:
        raise ValueError("No published parameter set")
    row = index["ids"].index(site_id)
    col = next((i for i, feature in enumerate(record["features"]) if feature["id"] == feature_id), None)
    if col is None:
        raise ValueError("Unknown mechanical parameter")
    feature = record["features"][col]
    file = index["row_files"][row]
    origin = {"run_id": record["run_id"], "node_id": feature["node_id"], "record_file": file, "metric_key": str(keys[row, col])}
    node, result = None, None
    if file:
        path = store.path / "preprocessing" / "runs" / record["run_id"] / "curves" / file
        if path.exists():
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != record["source_hashes"].get(file):
                raise ValueError("The producing fit record has changed")
            result = json.loads(raw)
            node = next((item for item in result["nodes"] if item["node_id"] == feature["node_id"]), None)
            origin.update(acquisition_id=result["acquisition_id"], curve_index=result["curve_index"])
    metrics = node.get("metrics", {}) if node else {}
    if keys[row, col]:
        metrics = metrics.get(str(keys[row, col]), {})
    return {"feature": feature, "feature_set_id": record["id"], "feature_set_name": record["name"],
            "value": float(values[row, col]) if np.isfinite(values[row, col]) else None,
            "quality": QUALITY[int(quality[row, col])], "origin": origin, "metrics": metrics,
            "warnings": metrics.get("fit_warnings", []) + ([node["error"]] if node and node.get("error") else []),
            "plots": node.get("plots", []) if node else []}


def query_features(store, query):
    from mechscape.application.legacy_state import observation_matrix

    set_ids = {ref.feature_set_id for ref in query.feature_refs}
    if len(set_ids) > 1:
        raise ValueError("A feature query uses one parameter set; compare sets in separate queries")
    set_id = next(iter(set_ids), None)
    table = parameter_table(store, set_id)
    record = table.uns.get("mechanical_feature_set")
    for ref in query.feature_refs:
        if not record or ref.feature_set_hash != record["content_hash"]:
            raise ValueError("Parameter-set hash does not match the saved reference")
    names = [ref.feature_id for ref in query.feature_refs] or query.channels
    if not names or len(set(names)) != len(names) or any(name not in table.var_names for name in names):
        raise ValueError("Select valid, distinct parameters")
    ids = table.obs["niche_id"].astype(str).to_numpy()
    coords = np.asarray(table.obsm["spatial"], dtype=float)
    mask = np.ones(len(ids), dtype=bool)
    if not query.include_excluded:
        from mechscape.io.workspace import excluded_niche_ids
        mask &= ~np.isin(ids, list(excluded_niche_ids(store.path)))
    if query.collection_id:
        mask &= table.obs["collection_id"].astype(str).to_numpy() == query.collection_id
    if query.site_ids is not None:
        unknown = set(query.site_ids) - set(ids)
        if unknown:
            raise ValueError("Selection contains unavailable niche IDs")
        mask &= np.isin(ids, query.site_ids)
    if query.bbox:
        x0, y0, x1, y1 = query.bbox
        if not np.isfinite(query.bbox).all():
            raise ValueError("Bounding box must be finite")
        mask &= (coords[:, 0] >= min(x0, x1)) & (coords[:, 0] <= max(x0, x1))
        mask &= (coords[:, 1] >= min(y0, y1)) & (coords[:, 1] <= max(y0, y1))
    values = observation_matrix(table, names, query.frequency_hz)
    assessed = np.full(values.shape, 2, dtype="uint8")
    if record:
        for col, name in enumerate(names):
            source = next((i for i, feature in enumerate(record["features"]) if feature["id"] == name), None)
            if source is not None:
                assessed[:, col] = table.uns["mechanical_feature_quality"][:, source]
    eligible = np.isin(assessed, [QUALITY.index(state) for state in query.quality])
    values = values.copy()
    values[~eligible] = np.nan
    return table, names, ids, mask, values, assessed


def feature_summary(store, query):
    table, names, ids, mask, values, quality = query_features(store, query)
    result = []
    for col, name in enumerate(names):
        finite = values[mask, col]
        finite = finite[np.isfinite(finite)]
        bins, edges = np.histogram(finite, bins=min(28, max(6, int(np.sqrt(len(finite)))))) if len(finite) else ([], [])
        result.append({"channel": name, "label": str(table.var.loc[name].get("quantity", name)),
            "unit": str(table.var.loc[name].get("unit", "")), "n": len(finite), "missing": int(mask.sum()) - len(finite),
            "quality": {state: int((quality[mask, col] == i).sum()) for i, state in enumerate(QUALITY)},
            "mean": float(finite.mean()) if len(finite) else None, "median": float(np.median(finite)) if len(finite) else None,
            "min": float(finite.min()) if len(finite) else None, "max": float(finite.max()) if len(finite) else None,
            "histogram": {"counts": np.asarray(bins).tolist(), "edges": np.asarray(edges).tolist()}})
    return {"total": int(mask.sum()), "features": result, "feature_set_id": table.uns.get("mechanical_feature_set", {}).get("id")}
