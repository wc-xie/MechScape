"""
Contact Point Detection for AFM force curves.

Four methods are implemented:
  - 'threshold'  : force exceeds baseline + n_sigma * std
  - 'rov'        : ratio-of-variances (fast, good for stiff samples)
  - 'gof'        : goodness-of-fit iterative Hertz fitting (most robust)
  - 'cnn'        : CNN/ML-based (requires a trained model file)

All return ContactPointResult with (poc_height_m, poc_force_N, index).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import Literal, Optional

import numpy as np
from scipy.optimize import curve_fit


@dataclass
class ContactPointResult:
    poc_height: float    # piezo height at contact point, meters
    poc_force: float     # force at contact point, Newtons
    poc_index: int       # array index
    method: str
    confidence: float    # 0–1 quality indicator (method-specific)


class ContactPointDetector:
    """
    Detects the contact point on the extend (approach) force curve.

    Parameters
    ----------
    method : str
        Detection method: 'threshold', 'rov', 'gof', 'cnn'.
    tip_geometry : str
        'sphere', 'cone', or 'flat' — used by the GoF method.
    tip_param : float
        Tip radius (m) for sphere/flat; half-angle (rad) for cone.
    n_sigma : float
        Threshold multiplier for 'threshold' method.
    min_contact_fraction : float
        Minimum fraction of data points after detected CP for GoF search.
    model_path : str, optional
        Path to a saved CNN/ML model file for 'cnn' method.
    """

    def __init__(
        self,
        method: Literal['threshold', 'rov', 'gof', 'cnn'] = 'gof',
        tip_geometry: str = 'sphere',
        tip_param: float = 10e-6,
        n_sigma: float = 3.0,
        min_contact_fraction: float = 0.1,
        model_path: Optional[str] = None,
        spring_constant: float = 0.0,
    ):
        self.method = method
        self.tip_geometry = tip_geometry
        self.tip_param = tip_param
        self.n_sigma = n_sigma
        self.min_contact_fraction = min_contact_fraction
        self.model_path = model_path
        self.spring_constant = spring_constant   # N/m — used by GoF for proper indentation
        self._ml_model = None

    def detect(
        self,
        height: np.ndarray,
        force: np.ndarray,
    ) -> ContactPointResult:
        """
        Detect the contact point.

        Parameters
        ----------
        height : array
            Piezo height in meters (monotonically changing, approach).
        force : array
            Baseline-subtracted force in Newtons.

        Returns
        -------
        ContactPointResult
        """
        if self.method == 'threshold':
            return self._threshold(height, force)
        elif self.method == 'rov':
            return self._rov(height, force)
        elif self.method == 'gof':
            return self._gof(height, force)
        elif self.method == 'cnn':
            return self._cnn(height, force)
        else:
            raise ValueError(f"Unknown contact point method: '{self.method}'")

    # ------------------------------------------------------------------
    # Method 1: Force threshold
    # ------------------------------------------------------------------
    def _threshold(self,
                   height: np.ndarray,
                   force: np.ndarray) -> ContactPointResult:
        n_base = max(10, int(len(force) * 0.15))
        baseline_std  = float(np.std(force[:n_base]))
        baseline_mean = float(np.mean(force[:n_base]))
        threshold = baseline_mean + self.n_sigma * baseline_std

        indices = np.where(force > threshold)[0]
        if len(indices) == 0:
            # No crossing found — return last point
            idx = len(force) - 1
        else:
            idx = int(indices[0])

        return ContactPointResult(
            poc_height=float(height[idx]),
            poc_force=float(force[idx]),
            poc_index=idx,
            method='threshold',
            confidence=float(np.clip(baseline_std * 1e9, 0, 1)),  # rough indicator
        )

    # ------------------------------------------------------------------
    # Method 2: Ratio of Variances (RoV)
    # ------------------------------------------------------------------
    def _rov(self,
             height: np.ndarray,
             force: np.ndarray) -> ContactPointResult:
        n = len(force)
        min_pts = max(5, int(n * 0.05))
        best_idx = min_pts
        best_rov = -np.inf

        for i in range(min_pts, n - min_pts):
            var_before = np.var(force[:i])
            var_after  = np.var(force[i:])
            if var_before > 0:
                rov = var_after / var_before
                if rov > best_rov:
                    best_rov = rov
                    best_idx = i

        # Refine with a small window around the best index
        idx = best_idx

        return ContactPointResult(
            poc_height=float(height[idx]),
            poc_force=float(force[idx]),
            poc_index=idx,
            method='rov',
            confidence=float(np.tanh(best_rov / 10.0)),
        )

    # ------------------------------------------------------------------
    # Method 3: Goodness-of-Fit (iterative Hertz)
    # ------------------------------------------------------------------
    def _gof(self,
             height: np.ndarray,
             force: np.ndarray) -> ContactPointResult:
        n = len(force)
        min_pts = max(10, int(n * self.min_contact_fraction))
        max_poc  = n - min_pts

        best_idx   = 0
        best_r2    = -np.inf
        hertz_fn   = self._hertz_function()

        for i in range(0, max_poc, max(1, max_poc // 200)):
            # Candidate CP at index i
            h0   = height[i]
            f0   = force[i]
            f_c  = force[i:]  - f0

            # Proper indentation: piezo displacement minus cantilever bending.
            # JPK convention: height decreases during approach, so (h0 - height) > 0
            # after contact. spring_constant converts force increment to deflection.
            if self.spring_constant > 0:
                delta = (h0 - height[i:]) - f_c / self.spring_constant
            else:
                # Fallback: use height-only proxy if k is unknown
                delta = h0 - height[i:]
            mask  = delta > 0
            if mask.sum() < min_pts:
                continue

            d_fit = delta[mask]
            f_fit = f_c[mask]

            try:
                popt, _ = curve_fit(
                    hertz_fn, d_fit, f_fit,
                    p0=[1e3],
                    bounds=(0, np.inf),
                    maxfev=200,
                )
                f_pred = hertz_fn(d_fit, *popt)
                ss_res = np.sum((f_fit - f_pred) ** 2)
                ss_tot = np.sum((f_fit - f_fit.mean()) ** 2)
                r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else -np.inf
                if r2 > best_r2:
                    best_r2  = r2
                    best_idx = i
            except (RuntimeError, ValueError):
                continue

        idx = best_idx
        return ContactPointResult(
            poc_height=float(height[idx]),
            poc_force=float(force[idx]),
            poc_index=idx,
            method='gof',
            confidence=float(np.clip(best_r2, 0, 1)),
        )

    def _hertz_function(self):
        """Return a Hertz model F(delta, E_eff) for the configured geometry."""
        geom = self.tip_geometry
        param = self.tip_param

        if geom == 'sphere':
            R = param
            def _f(delta, E_eff):
                return (4.0 / 3.0) * E_eff * np.sqrt(R) * np.abs(delta) ** 1.5
        elif geom == 'cone':
            alpha = param
            def _f(delta, E_eff):
                return (2.0 / np.pi) * E_eff * np.tan(alpha) * delta ** 2
        else:  # flat punch
            R = param
            def _f(delta, E_eff):
                return 2.0 * E_eff * R * np.abs(delta)

        return _f

    # ------------------------------------------------------------------
    # Method 4: CNN / ML
    # ------------------------------------------------------------------
    def _cnn(self,
             height: np.ndarray,
             force: np.ndarray) -> ContactPointResult:
        """
        CNN-based contact point detection.

        Expects a model at self.model_path that accepts a normalised force
        curve and outputs the fractional contact-point position (0–1).

        Falls back to GoF if the model cannot be loaded.
        """
        if self._ml_model is None and self.model_path:
            self._ml_model = self._load_ml_model(self.model_path)

        if self._ml_model is None:
            warnings.warn(
                "CNN model not available; falling back to 'gof' method.",
                RuntimeWarning, stacklevel=3,
            )
            return self._gof(height, force)

        # Normalise and run inference
        f_norm = (force - force.min()) / (force.ptp() + 1e-30)
        n = len(f_norm)

        # Resample to fixed length expected by model (1024 points)
        target_len = 1024
        idx_orig = np.linspace(0, n - 1, target_len)
        f_resampled = np.interp(idx_orig, np.arange(n), f_norm)

        try:
            import numpy as np_
            x_in = f_resampled.astype(np_.float32)[np_.newaxis, np_.newaxis, :]
            pred = self._ml_model(x_in)  # expected: fractional CP position
            frac = float(np.clip(pred, 0, 1))
            idx  = int(round(frac * (n - 1)))
        except Exception as exc:
            warnings.warn(f"CNN inference failed ({exc}); using GoF.", RuntimeWarning)
            return self._gof(height, force)

        return ContactPointResult(
            poc_height=float(height[idx]),
            poc_force=float(force[idx]),
            poc_index=idx,
            method='cnn',
            confidence=0.9,  # model-specific
        )

    @staticmethod
    def _load_ml_model(path: str):
        """Try to load a PyTorch or sklearn model from disk."""
        try:
            import torch
            model = torch.load(path, map_location='cpu')
            model.eval()
            def _infer(x):
                import torch as _t
                with _t.no_grad():
                    return float(model(_t.tensor(x)).squeeze())
            return _infer
        except ImportError:
            pass
        try:
            import joblib
            model = joblib.load(path)
            def _infer(x):
                return float(model.predict(x.reshape(1, -1))[0])
            return _infer
        except Exception:
            return None
