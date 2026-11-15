"""Deterministic core analyses for selected mechanomics observations."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.spatial import cKDTree, distance
from scipy.stats import mannwhitneyu, spearmanr

from mechscape.server.contracts import AnalysisRequest, SelectionGroup


def _finite_table(adata, channels: list[str]) -> tuple[np.ndarray, list[str], np.ndarray]:
    names = channels or list(adata.var_names)
    missing = [name for name in names if name not in adata.var_names]
    if missing:
        raise ValueError(f"unknown channels: {', '.join(missing)}")
    matrix = np.asarray(adata[:, names].X, dtype=float)
    ids = adata.obs["niche_id"].astype(str).to_numpy()
    return matrix, names, ids


def _json_number(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None


def _bh_fdr(p_values: list[float]) -> list[float]:
    if not p_values:
        return []
    p = np.asarray(p_values, dtype=float)
    order = np.argsort(p)
    ranked = p[order]
    adjusted = np.minimum.accumulate((ranked * len(p) / np.arange(1, len(p) + 1))[::-1])[::-1]
    out = np.empty_like(adjusted)
    out[order] = np.clip(adjusted, 0, 1)
    return out.tolist()


def _group_members(groups: list[SelectionGroup], group_id: str) -> set[str]:
    group = next((item for item in groups if item.id == group_id), None)
    if group is None:
        raise ValueError(f"selection group {group_id!r} does not exist")
    return set(group.niche_ids)


def _group_compare(adata, request: AnalysisRequest, groups: list[SelectionGroup]) -> dict[str, Any]:
    if len(request.group_ids) != 2:
        raise ValueError("group comparison requires exactly two groups")
    matrix, names, ids = _finite_table(adata, request.channels)
    member_a = _group_members(groups, request.group_ids[0])
    member_b = _group_members(groups, request.group_ids[1])
    mask_a = np.array([item in member_a for item in ids])
    mask_b = np.array([item in member_b for item in ids])
    if mask_a.sum() < 2 or mask_b.sum() < 2:
        raise ValueError("each comparison group needs at least two observations")
    rows = []
    p_values = []
    for index, name in enumerate(names):
        a = matrix[mask_a, index]
        b = matrix[mask_b, index]
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        if len(a) < 2 or len(b) < 2:
            stat = p_value = effect = float("nan")
        else:
            stat, p_value = mannwhitneyu(a, b, alternative="two-sided")
            effect = 2 * stat / (len(a) * len(b)) - 1
        p_values.append(float(p_value))
        rows.append({
            "channel": name,
            "n_a": len(a),
            "n_b": len(b),
            "median_a": _json_number(np.nanmedian(a) if len(a) else np.nan),
            "median_b": _json_number(np.nanmedian(b) if len(b) else np.nan),
            "rank_biserial": _json_number(effect),
            "p_value": _json_number(p_value),
        })
    valid = [value if np.isfinite(value) else 1.0 for value in p_values]
    for row, adjusted in zip(rows, _bh_fdr(valid)):
        row["q_value"] = adjusted
    return {"groups": request.group_ids, "rows": rows}


def _correlation(adata, request: AnalysisRequest) -> dict[str, Any]:
    matrix, names, _ = _finite_table(adata, request.channels)
    rows = []
    p_values = []
    for left in range(len(names)):
        for right in range(left + 1, len(names)):
            valid = np.isfinite(matrix[:, left]) & np.isfinite(matrix[:, right])
            if valid.sum() < 3:
                rho = p_value = float("nan")
            else:
                rho, p_value = spearmanr(matrix[valid, left], matrix[valid, right])
            rows.append({"channel_a": names[left], "channel_b": names[right], "n": int(valid.sum()),
                         "rho": _json_number(rho), "p_value": _json_number(p_value)})
            p_values.append(float(p_value) if np.isfinite(p_value) else 1.0)
    for row, adjusted in zip(rows, _bh_fdr(p_values)):
        row["q_value"] = adjusted
    return {"channels": names, "rows": rows}


def _impute_scale(matrix: np.ndarray) -> tuple[np.ndarray, list[int]]:
    keep = np.flatnonzero(np.isfinite(matrix).sum(axis=0) >= max(2, matrix.shape[0] // 2))
    if not len(keep):
        raise ValueError("no channels have enough finite observations")
    values = matrix[:, keep].copy()
    medians = np.nanmedian(values, axis=0)
    row, col = np.where(~np.isfinite(values))
    values[row, col] = medians[col]
    means = values.mean(axis=0)
    stds = values.std(axis=0)
    stds[stds == 0] = 1.0
    return (values - means) / stds, keep.tolist()


def _scale_inputs(matrix, request):
    if request.missing_policy == "legacy":
        values, keep = _impute_scale(matrix)
        return values, keep, None
    values = matrix.copy()
    missing = ~np.isfinite(values)
    medians = np.nanmedian(values, axis=0)
    if missing.any():
        if request.missing_policy != "median":
            raise ValueError("PCA/clustering inputs require complete cases or explicit median imputation")
        row, col = np.where(missing)
        values[row, col] = medians[col]
    means, stds = values.mean(axis=0), values.std(axis=0)
    if not np.isfinite(values).all() or (stds == 0).any():
        raise ValueError("Analysis inputs are insufficient or constant")
    return (values - means) / stds, list(range(matrix.shape[1])), {
        "missing_policy": request.missing_policy, "imputed_counts": missing.sum(axis=0).tolist(),
        "medians": medians.tolist(), "means": means.tolist(), "scales": stds.tolist()}


def _pca(adata, request: AnalysisRequest) -> dict[str, Any]:
    matrix, names, ids = _finite_table(adata, request.channels)
    values, keep, preprocessing = _scale_inputs(matrix, request)
    u, singular, vt = np.linalg.svd(values, full_matrices=False)
    components = min(int(request.params.get("components", 3)), vt.shape[0])
    scores = u[:, :components] * singular[:components]
    variance = singular ** 2 / max(1, values.shape[0] - 1)
    ratio = variance / variance.sum() if variance.sum() else variance
    result = {
        "channels": [names[index] for index in keep],
        "n_components": components,
        "explained_variance_ratio": ratio[:components].tolist(),
        "scores": [{"niche_id": str(site_id), "values": row.tolist()} for site_id, row in zip(ids, scores)],
        "loadings": vt[:components].T.tolist(),
    }
    if preprocessing is not None:
        result["preprocessing"] = preprocessing
    return result


def _cluster(adata, request: AnalysisRequest) -> dict[str, Any]:
    from scipy.cluster.vq import kmeans2

    matrix, names, ids = _finite_table(adata, request.channels)
    values, keep, preprocessing = _scale_inputs(matrix, request)
    clusters = int(request.params.get("clusters", 4))
    if not 2 <= clusters <= min(12, len(values)):
        raise ValueError("clusters must be between 2 and min(12, number of observations)")
    rng = np.random.default_rng(request.seed)
    centroids, labels = kmeans2(values, clusters, minit="++", seed=rng, iter=50)
    result = {
        "channels": [names[index] for index in keep],
        "clusters": clusters,
        "assignments": [{"niche_id": str(site_id), "cluster": int(label) + 1}
                        for site_id, label in zip(ids, labels)],
        "centroids": centroids.tolist(),
    }
    if preprocessing is not None:
        result["preprocessing"] = preprocessing
    return result


def _knn(coords: np.ndarray, neighbors: int) -> np.ndarray:
    k = min(max(2, neighbors), len(coords) - 1)
    tree = cKDTree(coords)
    _, indices = tree.query(coords, k=k + 1)
    weights = np.zeros((len(coords), len(coords)), dtype=float)
    for row, linked in enumerate(indices[:, 1:]):
        weights[row, linked] = 1.0
    return np.maximum(weights, weights.T)


def _moran(adata, request: AnalysisRequest) -> dict[str, Any]:
    matrix, names, ids = _finite_table(adata, request.channels)
    coords = np.asarray(adata.obsm["spatial"], dtype=float)
    weights = _knn(coords, int(request.params.get("neighbors", 8)))
    weight_sum = weights.sum()
    rows = []
    local = []
    for index, name in enumerate(names):
        values = matrix[:, index]
        valid = np.isfinite(values)
        if valid.sum() < 4:
            rows.append({"channel": name, "moran_i": None, "n": int(valid.sum())})
            continue
        z = values.copy()
        z[~valid] = np.nanmean(z)
        z -= z.mean()
        denominator = np.sum(z ** 2)
        moran_i = len(z) / weight_sum * np.sum(weights * np.outer(z, z)) / denominator
        local_i = z * (weights @ z) / (denominator / len(z))
        rows.append({"channel": name, "moran_i": float(moran_i), "n": int(valid.sum())})
        if index == 0:
            local = [{"niche_id": str(site_id), "local_i": float(value)}
                     for site_id, value in zip(ids, local_i)]
    return {"rows": rows, "local": local, "neighbors": int(request.params.get("neighbors", 8))}


def _variogram(adata, request: AnalysisRequest) -> dict[str, Any]:
    matrix, names, _ = _finite_table(adata, request.channels)
    coords = np.asarray(adata.obsm["spatial"], dtype=float)
    bins = max(4, min(30, int(request.params.get("bins", 12))))
    distances = distance.pdist(coords)
    rows = []
    for index, name in enumerate(names):
        values = matrix[:, index]
        valid = np.isfinite(values)
        if valid.sum() < 4:
            continue
        channel_dist = distance.pdist(coords[valid])
        semivariance = 0.5 * distance.pdist(values[valid, None], metric="sqeuclidean")
        edges = np.linspace(0, np.nanmax(channel_dist), bins + 1)
        lag_rows = []
        for left, right in zip(edges[:-1], edges[1:]):
            mask = (channel_dist >= left) & (channel_dist < right)
            if mask.any():
                lag_rows.append({"lag_um": float((left + right) / 2),
                                 "semivariance": float(np.mean(semivariance[mask])),
                                 "pairs": int(mask.sum())})
        rows.append({"channel": name, "lags": lag_rows})
    return {"rows": rows, "max_distance_um": _json_number(np.nanmax(distances) if len(distances) else np.nan)}


def run_guided_analysis(adata, request: AnalysisRequest, groups: list[SelectionGroup]) -> dict[str, Any]:
    collection_ids = request.params.get("collection_ids", [])
    if isinstance(collection_ids, str):
        collection_ids = [collection_ids]
    collection_ids = [str(item) for item in collection_ids if str(item)]
    if "collection_id" in adata.obs:
        available = sorted(set(adata.obs["collection_id"].astype(str)))
        if not collection_ids and len(available) > 1:
            raise ValueError(
                "Choose an active scan collection before analysis. Combining resolutions "
                "requires the explicit combine_collections option."
            )
        unknown = sorted(set(collection_ids) - set(available))
        if unknown:
            raise ValueError(f"unknown scan collections: {', '.join(unknown)}")
        if len(collection_ids) > 1 and not bool(request.params.get("combine_collections")):
            raise ValueError("Combining scan resolutions requires combine_collections=true")
        if collection_ids:
            mask = adata.obs["collection_id"].astype(str).isin(collection_ids).to_numpy()
            adata = adata[mask].copy()

    dependent = {
        str(name) for name in adata.var_names
        if "frequency_dependent" in adata.var.columns
        and bool(adata.var.loc[name, "frequency_dependent"])
    }
    selected_channels = request.channels or list(map(str, adata.var_names))
    selected_dependent = [name for name in selected_channels if name in dependent]
    frequency = request.params.get("frequency_hz")
    if selected_dependent:
        if frequency is None:
            raise ValueError(
                "Choose frequency_hz for frequency-dependent channels; frequency is never collapsed automatically."
            )
        import json

        raw_layers = adata.uns.get("frequency_layers", {})
        if isinstance(raw_layers, str):
            raw_layers = json.loads(raw_layers)
        layer = next(
            (
                str(name) for value, name in dict(raw_layers).items()
                if abs(float(value) - float(frequency)) <= 1e-6
            ),
            None,
        )
        if layer is None or layer not in adata.layers:
            raise ValueError(f"frequency {float(frequency):g} Hz is not available")
        combined = np.asarray(adata.X, dtype=float).copy()
        dynamic = np.asarray(adata.layers[layer], dtype=float)
        for name in selected_dependent:
            index = int(adata.var_names.get_loc(name))
            combined[:, index] = dynamic[:, index]
        adata.X = combined

    operations = {
        "group_compare": lambda: _group_compare(adata, request, groups),
        "correlation": lambda: _correlation(adata, request),
        "pca": lambda: _pca(adata, request),
        "cluster": lambda: _cluster(adata, request),
        "moran": lambda: _moran(adata, request),
        "variogram": lambda: _variogram(adata, request),
    }
    result = operations[request.kind]()
    result["scan_selection"] = {
        "collection_ids": collection_ids,
        "combine_collections": bool(request.params.get("combine_collections")),
        "frequency_hz": float(frequency) if frequency is not None else None,
    }
    return result
