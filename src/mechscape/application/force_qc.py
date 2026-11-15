"""Preview QC candidates without changing fitted values or interpreting tissue identity."""

from __future__ import annotations

import hashlib
import json
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version

import numpy as np

from mechscape.application.processing.features import QUALITY, project_revision, query_features


def _library_version(distribution: str) -> str:
    try:
        return version(distribution)
    except PackageNotFoundError:
        module = "sklearn" if distribution == "scikit-learn" else distribution.replace("-", "_")
        return str(getattr(import_module(module), "__version__", "unknown"))


def preview_qc(store, request, groups):
    table, names, ids, mask, values, quality = query_features(store, request.query)
    if len(names) > 32:
        raise ValueError("QC supports at most 32 parameters per review")
    rows = np.flatnonzero(mask)
    if not len(rows):
        raise ValueError("No points in this QC population")
    if len(rows) > 50_000:
        raise ValueError("QC previews support 50,000 points; choose a smaller collection or selection")
    matrix = values[rows].copy()
    scoped_ids = ids[rows].astype(str).tolist()
    coordinates = np.asarray(table.obsm["spatial"], dtype=float)[rows]
    specs = [{"id": name, "label": str(table.var.loc[name].get("quantity", name)),
              "unit": str(table.var.loc[name].get("unit", ""))} for name in names]
    result = {"mode": request.mode, "population": len(rows), "features": specs,
              "reviewable_ids": scoped_ids, "candidate_ids": [], "unprojected_ids": [],
              "points": [], "warnings": [], "thresholds": {},
              "parameter_set": table.uns.get("mechanical_feature_set", {}).get("id"),
              "quality_counts": {state: int((quality[rows] == code).sum()) for code, state in enumerate(QUALITY)}}
    if request.mode == "outlier":
        if len(names) != 1:
            raise ValueError("Outlier review requires exactly one parameter")
        column = matrix[:, 0]
        finite = np.isfinite(column)
        if request.method == "status":
            flagged = np.isin(quality[rows, 0], [QUALITY.index("failed"), QUALITY.index("review_required")])
        elif request.method == "range":
            if request.lower is None and request.upper is None:
                raise ValueError("Enter at least one finite range bound")
            if request.lower is not None and request.upper is not None and request.lower >= request.upper:
                raise ValueError("Lower bound must be smaller than upper bound")
            low, high = request.lower, request.upper
            flagged = finite & (((column < low) if low is not None else False) |
                                ((column > high) if high is not None else False))
            result["thresholds"] = {"lower": low, "upper": high}
        else:
            if finite.sum() < 5:
                raise ValueError("Statistical outlier review requires at least five finite values")
            sample = column[finite]
            if request.method == "mad":
                from scipy.stats import median_abs_deviation
                center = float(np.median(sample))
                spread = float(median_abs_deviation(sample, scale="normal"))
                low, high = center - request.threshold * spread, center + request.threshold * spread
            else:
                q1, q3 = np.percentile(sample, [25, 75])
                spread = float(q3 - q1)
                low, high = float(q1 - request.threshold * spread), float(q3 + request.threshold * spread)
            if not np.isfinite([low, high, spread]).all():
                raise ValueError("Outlier thresholds overflow; review parameter magnitudes or use manual bounds")
            if spread == 0:
                flagged = np.zeros(len(rows), dtype=bool)
                result["warnings"].append("Zero spread: no automatic outliers. Review a manual range instead.")
            else:
                flagged = finite & (((column < low) if request.tail != "high" else False) |
                                    ((column > high) if request.tail != "low" else False))
            result["thresholds"] = {"lower": low, "upper": high, "spread": spread}
        result["candidate_ids"] = np.asarray(scoped_ids)[flagged].tolist()
        result["finite"] = int(finite.sum())
        result["missing"] = int((~finite).sum())
        point_rows = np.flatnonzero(flagged)
    else:
        from sklearn.decomposition import PCA
        from sklearn.preprocessing import RobustScaler, StandardScaler

        finite_columns = [column[np.isfinite(column)] for column in matrix.T]
        keep = [i for i, column in enumerate(finite_columns) if len(column) >= 3 and np.any(column != column[0])]
        result["dropped_features"] = [specs[i] for i in range(len(names)) if i not in keep]
        if len(keep) < 2:
            raise ValueError("PCA QC needs at least two nonconstant parameters with three finite values each")
        usable = matrix[:, keep]
        missing = ~np.isfinite(usable)
        # Never project an entirely unmeasured point onto an imputed median cluster.
        projectable = ~missing.all(axis=1) if request.missing_policy == "median" else ~missing.any(axis=1)
        result["unprojected_ids"] = np.asarray(scoped_ids)[~projectable].tolist()
        if projectable.sum() < 3:
            raise ValueError("PCA QC needs at least three projectable points")
        complete = usable[projectable].copy()
        absent = ~np.isfinite(complete)
        medians = np.asarray([np.median(finite_columns[i]) for i in keep])
        rr, cc = np.where(absent)
        complete[rr, cc] = medians[cc]
        scaler = RobustScaler() if request.scaling == "robust" else StandardScaler()
        scaled = scaler.fit_transform(complete)
        if not np.isfinite(scaled).all():
            raise ValueError("PCA scaling overflow; review parameter magnitudes")
        pca = PCA(n_components=2, svd_solver="full")
        scores = pca.fit_transform(scaled)
        if not np.isfinite(scores).all() or not np.isfinite(pca.explained_variance_ratio_).all():
            raise ValueError("No finite PCA variance after missing-value handling")
        result.update(explained_variance_ratio=pca.explained_variance_ratio_.tolist(),
                      loadings=[{**specs[i], "values": pca.components_[:, col].tolist()} for col, i in enumerate(keep)],
                      preprocessing={"scaling": request.scaling, "missing_policy": request.missing_policy,
                                     "medians": medians.tolist(), "imputed_counts": absent.sum(axis=0).tolist(),
                                     "centers": (scaler.center_ if request.scaling == "robust" else scaler.mean_).tolist(),
                                     "scales": scaler.scale_.tolist()})
        if absent.any():
            result["warnings"].append(f"{int(absent.sum())} values imputed for exploratory QC; fitted parameters remain unchanged.")
        if result["dropped_features"]:
            result["warnings"].append("Constant or insufficiently measured parameters were omitted from PCA.")
        result["scores"] = [{"niche_id": scoped_ids[i], "values": score.tolist()} for i, score in zip(np.flatnonzero(projectable), scores)]
        point_rows = np.arange(len(rows))
    result["points"] = [{"niche_id": scoped_ids[i], "x_um": float(coordinates[i, 0]) if np.isfinite(coordinates[i, 0]) else None,
        "y_um": float(coordinates[i, 1]) if np.isfinite(coordinates[i, 1]) else None,
        "values": [float(value) if np.isfinite(value) else None for value in matrix[i]],
        "quality": [QUALITY[int(code)] for code in quality[rows[i]]],
        "missing_count": int((~np.isfinite(matrix[i])).sum())} for i in point_rows]
    excluded = sorted({niche for group in groups if group.excluded for niche in group.niche_ids})
    context = {"request": request.model_dump(), "project_revision": project_revision(store),
               "excluded_ids": excluded, "parameter_set": table.uns.get("mechanical_feature_set", {}).get("content_hash"),
               "engine": "force-qc-1.0", "libraries": {name: _library_version(name) for name in ("numpy", "scipy", "scikit-learn")}, "ids": scoped_ids}
    digest = hashlib.sha256(json.dumps(context, sort_keys=True, allow_nan=False).encode())
    digest.update(matrix.astype("float64").tobytes())
    digest.update(coordinates.astype("float64").tobytes())
    digest.update(quality[rows].tobytes())
    result["preview_hash"] = digest.hexdigest()
    result["input_context"] = context
    frozen = table[rows, names].copy()
    frozen.X = matrix
    frozen.layers.clear()
    frozen.uns.clear()
    return result, frozen
