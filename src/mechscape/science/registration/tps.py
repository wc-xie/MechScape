"""
Thin-plate spline in 2-D (standard formulation).

    f(p) = a0 + a1·x + a2·y + Σ_i w_i · U(|p − c_i|),   U(r) = r² · log(r)

with optional Tikhonov regularisation ``smoothing`` on the kernel diagonal (0 =
exact interpolation).  Fitted from control-point correspondences ``src -> dst``.

A cleaner replacement for ``tools/(archive)/registration/transforms.py`` (whose
ad-hoc boundary-damping heuristics made it non-composable).
"""

from __future__ import annotations

import numpy as np
from scipy.spatial.distance import cdist


def _kernel(d: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        k = d**2 * np.log(d)
    k[~np.isfinite(k)] = 0.0
    return k


class ThinPlateSpline:
    """2-D TPS warp fitted from ``src`` (N,2) -> ``dst`` (N,2)."""

    def __init__(self, src: np.ndarray, dst: np.ndarray, smoothing: float = 0.0,
                 *, solver_version: str = "normalized-v1") -> None:
        src = np.asarray(src, dtype=float)
        dst = np.asarray(dst, dtype=float)
        if src.shape != dst.shape or src.ndim != 2 or src.shape[1] != 2:
            raise ValueError("src and dst must both be (N, 2) with the same N")
        if len(src) < 3:
            raise ValueError("TPS needs at least 3 control points")

        self.src = src
        self.dst = dst
        self.smoothing = float(smoothing)
        self.solver_version = solver_version

        if solver_version not in {"normalized-v1", "legacy-v1"}:
            raise ValueError(f"unsupported TPS solver: {solver_version}")
        if not np.isfinite(src).all() or not np.isfinite(dst).all():
            raise ValueError("TPS control points must be finite")
        if not np.isfinite(self.smoothing) or self.smoothing < 0:
            raise ValueError("TPS smoothing must be finite and non-negative")

        self._origin = src.mean(axis=0)
        self._scale = float(np.max(np.ptp(src, axis=0)))
        if solver_version == "normalized-v1":
            if self._scale <= 0 or np.linalg.matrix_rank(src - self._origin) < 2:
                raise ValueError("TPS control points must have non-collinear geometry")
            if len(np.unique(src, axis=0)) != len(src):
                raise ValueError("TPS control points must be distinct")
            self._controls = (src - self._origin) / self._scale
            self._output_origin = dst.mean(axis=0)
            points, values = self._controls, dst - self._output_origin
            # Isotropic normalization avoids losing the polynomial constraints
            # to the r^2 log(r) kernel at whole-slide coordinate magnitudes.
            penalty = self.smoothing / self._scale**2
        else:
            points, values, penalty = src, dst, self.smoothing

        n = len(src)
        K = _kernel(cdist(points, points))
        if penalty:
            K = K + penalty * np.eye(n)
        P = np.hstack([np.ones((n, 1)), points])        # (n, 3)
        L = np.block([[K, P], [P.T, np.zeros((3, 3))]])  # (n+3, n+3)
        Y = np.vstack([values, np.zeros((3, 2))])        # (n+3, 2)
        if solver_version == "legacy-v1":
            self.params = np.linalg.lstsq(L, Y, rcond=None)[0]
        else:
            try:
                self._normalized_params = np.linalg.solve(L, Y)
            except np.linalg.LinAlgError as exc:
                raise ValueError("TPS control-point system is singular") from exc
            weights = self._normalized_params[:n]
            affine = self._normalized_params[n:]
            linear = affine[1:] / self._scale
            radial_constant = np.sum(np.sum(points**2, axis=1)[:, None] * weights, axis=0)
            offset = affine[0] + self._output_origin - self._origin @ linear - np.log(self._scale) * radial_constant
            self.params = np.vstack([weights / self._scale**2, offset, linear])

    # ------------------------------------------------------------------ #
    @property
    def affine_part(self) -> np.ndarray:
        """The linear (a0, a1, a2) component as a 3x3 homogeneous xy->xy matrix."""
        a = self.params[-3:, :]           # rows: [a0; a1; a2], cols: [x, y]
        return np.array(
            [[a[1, 0], a[2, 0], a[0, 0]],
             [a[1, 1], a[2, 1], a[0, 1]],
             [0.0, 0.0, 1.0]]
        )

    def __call__(self, pts: np.ndarray) -> np.ndarray:
        pts = np.atleast_2d(np.asarray(pts, dtype=float))
        if self.solver_version == "normalized-v1":
            points = (pts - self._origin) / self._scale
            U = _kernel(cdist(points, self._controls))
            A = np.hstack([U, np.ones((len(points), 1)), points])
            return A @ self._normalized_params + self._output_origin
        U = _kernel(cdist(pts, self.src))                     # (m, n)
        A = np.hstack([U, np.ones((len(pts), 1)), pts])       # (m, n+3)
        return A @ self.params

    def inverse(self) -> "ThinPlateSpline":
        return ThinPlateSpline(self.dst, self.src, self.smoothing, solver_version=self.solver_version)

    def residuals(self) -> np.ndarray:
        """Per-control-point residual magnitude after fitting."""
        return np.linalg.norm(self(self.src) - self.dst, axis=1)

    # ------------------------------------------------------------------ #
    def to_dict(self) -> dict:
        return {
            "type": "thin_plate_spline",
            "src": self.src.tolist(),
            "dst": self.dst.tolist(),
            "smoothing": self.smoothing,
            "solver_version": self.solver_version,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ThinPlateSpline":
        # Old snapshots store landmarks rather than coefficients. Keep their
        # original solver so opening them does not silently change saved warps.
        return cls(np.array(d["src"]), np.array(d["dst"]), float(d.get("smoothing", 0.0)),
                   solver_version=d.get("solver_version", "legacy-v1"))
