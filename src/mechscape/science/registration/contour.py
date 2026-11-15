"""
Contour / ICP registration (headless).

Extracts a boundary from the tissue image (Otsu + morphology) and from the site
point cloud (concave / convex hull), then rigidly aligns moving -> fixed with
SVD-based ICP.  Algorithms lifted from ``util/contour_registration.py`` with the
napari/Qt shell removed.
"""

from __future__ import annotations

import numpy as np
from scipy.spatial import ConvexHull, Delaunay
from scipy.ndimage import gaussian_filter
from skimage import feature, filters, measure, morphology
from sklearn.neighbors import NearestNeighbors


def image_contour(image: np.ndarray, *, sigma: float = 2.0, min_size: int = 100) -> np.ndarray:
    """Largest tissue boundary as an ``(N, 2)`` array of ``(x, y)`` pixel coords."""
    img = np.asarray(image, dtype=float)
    if img.ndim == 3:
        img = img[..., :3] @ np.array([0.299, 0.587, 0.114]) if img.shape[-1] >= 3 else img[..., 0]
    img = (img - img.min()) / (img.ptp() + 1e-8)
    smoothed = gaussian_filter(img, sigma=sigma)

    mask = smoothed < filters.threshold_otsu(smoothed)      # tissue darker than background
    mask = morphology.binary_closing(mask, morphology.disk(3))
    mask = morphology.binary_opening(mask, morphology.disk(2))
    mask = morphology.remove_small_objects(mask, min_size=min_size)
    mask = morphology.remove_small_holes(mask, area_threshold=min_size)

    contours = measure.find_contours(mask.astype(float), 0.5)
    if not contours:
        contours = measure.find_contours(feature.canny(smoothed, sigma=sigma).astype(float), 0.5)
    if not contours:
        raise RuntimeError("could not extract a tissue contour from the image")

    largest = max(contours, key=len)          # (row, col) == (y, x)
    return largest[:, ::-1]                    # -> (x, y)


def points_hull(points: np.ndarray, alpha: float | None = None) -> np.ndarray:
    """Boundary of a 2-D point cloud: alpha shape (concave) or convex-hull fallback."""
    pts = np.asarray(points, dtype=float)[:, :2]
    if len(pts) < 4:
        raise ValueError("need >= 4 points for a hull")
    if alpha is None:
        return pts[ConvexHull(pts).vertices]

    tri = Delaunay(pts)
    edges: set[tuple[int, int]] = set()
    for simplex in tri.simplices:
        for i in range(3):
            a_i, b_i, c_i = simplex[i], simplex[(i + 1) % 3], simplex[(i + 2) % 3]
            a = np.linalg.norm(pts[a_i] - pts[b_i])
            b = np.linalg.norm(pts[b_i] - pts[c_i])
            c = np.linalg.norm(pts[c_i] - pts[a_i])
            s = (a + b + c) / 2
            area = np.sqrt(max(s * (s - a) * (s - b) * (s - c), 0))
            circ = (a * b * c) / (4 * area) if area > 0 else np.inf
            if circ < alpha:
                e = (min(a_i, b_i), max(a_i, b_i))
                edges.symmetric_difference_update({e})
    if not edges:
        return pts[ConvexHull(pts).vertices]
    order = list({p for e in edges for p in e})
    return pts[order]


def icp(source: np.ndarray, target: np.ndarray, *, max_iterations: int = 50,
        tolerance: float = 1e-4) -> tuple[np.ndarray, float, int]:
    """
    Rigid ICP: align ``source`` onto ``target``.

    Returns ``(matrix_3x3, final_mean_nn_distance, iterations)``.
    """
    src = np.asarray(source, dtype=float).copy()
    tgt = np.asarray(target, dtype=float)
    T = np.eye(3)
    nbrs = NearestNeighbors(n_neighbors=1).fit(tgt)
    prev = np.inf
    err = np.inf
    it = 0
    for it in range(1, max_iterations + 1):
        dist, idx = nbrs.kneighbors(src)
        matched = tgt[idx.ravel()]
        sc, tc = src.mean(0), matched.mean(0)
        H = (src - sc).T @ (matched - tc)
        U, _, Vt = np.linalg.svd(H)
        R = Vt.T @ U.T
        if np.linalg.det(R) < 0:
            Vt[-1] *= -1
            R = Vt.T @ U.T
        t = tc - R @ sc
        step = np.eye(3)
        step[:2, :2] = R
        step[:2, 2] = t
        src = (step @ np.c_[src, np.ones(len(src))].T).T[:, :2]
        T = step @ T
        err = float(dist.mean())
        if abs(prev - err) < tolerance:
            break
        prev = err
    return T, err, it
