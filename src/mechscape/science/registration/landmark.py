"""
Landmark-based registration: fit a transform from corresponding point pairs
(image pixels <-> site micrometres).
"""

from __future__ import annotations

from typing import Literal

import numpy as np
from skimage.transform import AffineTransform, EuclideanTransform, SimilarityTransform

from mechscape.science.registration.tps import ThinPlateSpline

LandmarkModel = Literal["affine", "similarity", "euclidean"]
_SKIMAGE = {
    "affine": AffineTransform,
    "similarity": SimilarityTransform,
    "euclidean": EuclideanTransform,
}


def fit_affine(src: np.ndarray, dst: np.ndarray, model: LandmarkModel = "affine") -> np.ndarray:
    """
    Least-squares fit of a 2-D ``model`` transform ``src -> dst``.

    Returns a 3x3 homogeneous matrix acting on ``(x, y)`` column vectors.
    """
    src = np.asarray(src, dtype=float)
    dst = np.asarray(dst, dtype=float)
    if src.shape != dst.shape or src.ndim != 2 or src.shape[1] != 2:
        raise ValueError("src and dst must both be (N, 2) with the same N")
    need = {"affine": 3, "similarity": 2, "euclidean": 2}[model]
    if len(src) < need:
        raise ValueError(f"{model} landmark fit needs >= {need} point pairs, got {len(src)}")
    required_rank = 2 if model == "affine" else 1
    if np.linalg.matrix_rank(src - src.mean(axis=0)) < required_rank:
        raise ValueError(f"{model} source landmarks have degenerate geometry")
    if np.linalg.matrix_rank(dst - dst.mean(axis=0)) < required_rank:
        raise ValueError(f"{model} destination landmarks have degenerate geometry")

    tf = _SKIMAGE[model]()
    if not tf.estimate(src, dst):
        raise ValueError(f"{model} landmark estimation failed")
    matrix = np.asarray(tf.params, dtype=float)
    if np.linalg.matrix_rank(matrix[:2, :2]) < 2:
        raise ValueError(f"{model} landmark fit produced a singular transform")
    return matrix


def fit_tps(src: np.ndarray, dst: np.ndarray, smoothing: float = 1.0) -> ThinPlateSpline:
    """Fit a thin-plate spline ``src -> dst``."""
    return ThinPlateSpline(src, dst, smoothing=smoothing)


def landmark_residuals(matrix_or_tps, src: np.ndarray, dst: np.ndarray) -> dict:
    """Residual statistics (px) after applying a transform to ``src``."""
    src = np.asarray(src, dtype=float)
    dst = np.asarray(dst, dtype=float)
    if isinstance(matrix_or_tps, ThinPlateSpline):
        mapped = matrix_or_tps(src)
    else:
        m = np.asarray(matrix_or_tps, dtype=float)
        h = np.hstack([src, np.ones((len(src), 1))])
        mapped = (m @ h.T).T[:, :2]
    err = np.linalg.norm(mapped - dst, axis=1)
    return {
        "n_landmarks": int(len(src)),
        "mean_error": float(err.mean()),
        "rms_error": float(np.sqrt((err**2).mean())),
        "max_error": float(err.max()),
        "residuals_px": [round(float(e), 3) for e in err],
    }


def jacobian_stats(matrix_or_tps, sample_pts: np.ndarray, eps: float = 1.0) -> dict:
    """
    Determinant of the local Jacobian at ``sample_pts`` (fold-over check).
    Negative values mean the transform flips orientation somewhere.
    """
    sample_pts = np.atleast_2d(np.asarray(sample_pts, dtype=float))

    def _map(p):
        if isinstance(matrix_or_tps, ThinPlateSpline):
            return matrix_or_tps(p)
        m = np.asarray(matrix_or_tps, dtype=float)
        h = np.hstack([p, np.ones((len(p), 1))])
        return (m @ h.T).T[:, :2]

    dets = []
    for p in sample_pts:
        px = _map(np.array([[p[0] + eps, p[1]], [p[0] - eps, p[1]]]))
        py = _map(np.array([[p[0], p[1] + eps], [p[0], p[1] - eps]]))
        j = np.array([(px[0] - px[1]) / (2 * eps), (py[0] - py[1]) / (2 * eps)]).T
        dets.append(float(np.linalg.det(j)))
    dets = np.array(dets)
    return {
        "jacobian_det_mean": float(dets.mean()),
        "jacobian_det_min": float(dets.min()),
        "jacobian_negative_count": int((dets < 0).sum()),
    }
