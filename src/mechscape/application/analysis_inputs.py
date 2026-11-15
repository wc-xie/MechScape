"""Freeze eligibility, values, membership, and coordinates before queuing."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy

import numpy as np
from anndata import AnnData

from mechscape.application.processing.features import QUALITY, parameter_table


def prepare_inputs(store, request, groups):
    from mechscape.application.legacy_state import observation_matrix

    refs = request.feature_refs
    sets = {ref.feature_set_id for ref in refs}
    if len(sets) > 1:
        raise ValueError("Choose one parameter set per analysis")
    table = parameter_table(store, next(iter(sets), None))
    feature_set = table.uns.get("mechanical_feature_set", {})
    names = [ref.feature_id for ref in refs] or request.channels or list(map(str, table.var_names))
    if len(set(names)) != len(names) or any(name not in table.var_names for name in names):
        raise ValueError("Select valid, distinct analysis parameters")
    if refs and request.channels and names != request.channels:
        raise ValueError("Channels must match the pinned feature references")
    for ref in refs:
        if ref.feature_set_hash != feature_set.get("content_hash"):
            raise ValueError("The parameter-set hash differs from the saved reference")
    ids = table.obs["niche_id"].astype(str).to_numpy()
    mask = np.ones(len(ids), dtype=bool)
    collection_ids = request.params.get("collection_ids", [])
    if isinstance(collection_ids, str):
        collection_ids = [collection_ids]
    if "collection_id" in table.obs:
        available = set(table.obs["collection_id"].astype(str))
        if set(collection_ids) - available:
            raise ValueError("Unknown scan collection")
        if not collection_ids and len(available) > 1:
            raise ValueError("Choose an active scan collection before analysis")
        if len(collection_ids) > 1 and not request.params.get("combine_collections"):
            raise ValueError("Combining scan resolutions requires explicit consent")
        if collection_ids:
            mask &= table.obs["collection_id"].astype(str).isin(collection_ids).to_numpy()
    if request.site_ids is not None:
        if set(request.site_ids) - set(ids):
            raise ValueError("Selection contains unavailable niche IDs")
        mask &= np.isin(ids, request.site_ids)
    excluded = {value for group in groups if group.excluded for value in group.niche_ids}
    n_excluded = int((mask & np.isin(ids, list(excluded))).sum())
    mask &= ~np.isin(ids, list(excluded))
    frequency = request.params.get("frequency_hz")
    dependent = [name for name in names if bool(table.var.loc[name].get("frequency_dependent", False))]
    if dependent and frequency is None:
        raise ValueError("Choose frequency_hz for frequency-dependent channels")
    matrix = observation_matrix(table, names, frequency).copy()
    coverage, resolved_refs = [], []
    quality_codes = [QUALITY.index(value) for value in request.quality]
    for col, name in enumerate(names):
        index = next((i for i, item in enumerate(feature_set.get("features", [])) if item["id"] == name), None)
        if index is not None:
            states = table.uns["mechanical_feature_quality"][:, index]
            matrix[~np.isin(states, quality_codes), col] = np.nan
            resolved_refs.append({"feature_set_id": feature_set["id"], "feature_set_hash": feature_set["content_hash"], "feature_id": name})
        else:
            states = np.full(len(ids), 2, dtype="uint8")
            if request.missing_policy != "legacy" and "not_assessed" not in request.quality:
                matrix[:, col] = np.nan
        coverage.append({"channel": name, "label": str(table.var.loc[name].get("quantity", name)),
            "unit": str(table.var.loc[name].get("unit", "")), "eligible": int(np.isfinite(matrix[mask, col]).sum()),
            "quality": {state: int((states[mask] == code).sum()) for code, state in enumerate(QUALITY)}})
    policy = request.missing_policy
    if resolved_refs and policy == "legacy":
        policy = "complete_cases"
    if policy == "pairwise" and request.kind not in {"correlation", "group_compare"}:
        raise ValueError("Pairwise missingness is only available for comparison and correlation")
    if policy == "median" and request.kind not in {"pca", "cluster"}:
        raise ValueError("Median imputation is an explicit PCA/clustering option")
    n_population = int(mask.sum())
    if policy == "complete_cases":
        mask &= np.isfinite(matrix).all(axis=1)
    if not mask.any():
        raise ValueError("No eligible observations; check selection, quality, and missing-data policy")
    if policy != "legacy":
        minimum = 4 if request.kind in {"moran", "variogram"} else 3 if request.kind in {"correlation", "pca", "cluster"} else 2
        if mask.sum() < minimum or any(item["eligible"] < minimum for item in coverage):
            raise ValueError("Insufficient eligible observations for this operation")
        if request.kind in {"pca", "cluster", "moran", "variogram", "correlation"}:
            constant = [name for col, name in enumerate(names) if np.nanstd(matrix[mask, col]) == 0]
            if constant:
                raise ValueError("Constant parameters cannot be analyzed: " + ", ".join(constant))
    frozen_groups = deepcopy(groups)
    if request.kind == "group_compare":
        selected = [group for group in frozen_groups if group.id in request.group_ids]
        if len(selected) != 2 or len(request.group_ids) != 2:
            raise ValueError("Choose two groups")
        available_ids = set(ids[mask])
        memberships = [set(group.niche_ids) & available_ids for group in selected]
        if memberships[0] & memberships[1]:
            raise ValueError("Independent comparison groups overlap")
        for members in memberships:
            rows = np.isin(ids, list(members)) & mask
            if any(np.isfinite(matrix[rows, col]).sum() < 2 for col in range(len(names))):
                raise ValueError("Each group needs at least two eligible values per parameter")
    selected_table = table[mask, names].copy()
    selected_table.X = matrix[mask]
    selected_table.layers.clear()
    selected_table.var["frequency_dependent"] = False
    selected_table.uns.clear()
    frozen = request.model_copy(deep=True)
    frozen.channels = names
    frozen.missing_policy = policy
    snapshot = {"schema_version": "1.0", "feature_refs": resolved_refs,
        "channels": names, "quality": request.quality, "missing_policy": policy,
        "population": n_population, "n_included": int(mask.sum()), "n_excluded": n_excluded,
        "n_missing_removed": n_population - int(mask.sum()), "coverage": coverage,
        "coordinate_system": "stage_um", "group_membership": [group.model_dump() for group in frozen_groups],
        "params": request.params, "seed": request.seed, "kind": request.kind,
        "active_preprocess_run": store.manifest.get("active_preprocess_run", "original")}
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, allow_nan=False).encode())
    digest.update(json.dumps(ids[mask].tolist()).encode())
    digest.update(np.asarray(selected_table.X, dtype="float64").tobytes())
    digest.update(np.asarray(selected_table.obsm["spatial"], dtype="float64").tobytes())
    snapshot["input_hash"] = digest.hexdigest()
    if request.preview_hash and request.preview_hash != snapshot["input_hash"]:
        raise ValueError("Analysis inputs changed; preview again")
    return selected_table, frozen, frozen_groups, snapshot


def save_input_snapshot(store, analysis_id, table, snapshot):
    from mechscape.application.processing.curve_workflow import atomic_json
    directory = store.path / "preprocessing" / "analysis-inputs" / analysis_id
    directory.mkdir(parents=True, exist_ok=False)
    temporary = directory / ".values.h5ad"
    table.write_h5ad(temporary)
    temporary.replace(directory / "values.h5ad")
    atomic_json(directory / "input.json", snapshot)
    return str((directory / "values.h5ad").relative_to(store.path))
