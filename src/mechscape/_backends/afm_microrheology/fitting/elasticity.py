"""
Elastic modulus fitting using contact mechanics models.

Three tip geometries are supported:

  sphere  — Hertz model:     F = (4/3) * E_red * sqrt(R) * delta^(3/2)
  cone    — Sneddon model:   F = (2/pi) * E_red * tan(alpha) * delta^2
  flat    — Flat punch:      F = 2 * E_red * R * delta

where E_red = E / (2*(1 - nu^2)) is the reduced (contact) modulus.
Young's modulus E is recovered as E = 2*(1-nu^2) * E_red.

The contact point (poc_height, poc_force) must be provided.
Only the contact region (after the CP) is fitted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

import numpy as np
from scipy.optimize import curve_fit


@dataclass
class ElasticResult:
    youngs_modulus_Pa: float     # E in Pascals
    contact_point_m: float       # poc_height in meters
    baseline_N: float            # force baseline offset
    contact_point_force_N: float # force at contact point
    residual_rms: float          # N
    r_squared: float
    geometry: str
    success: bool
    message: str = ''


def fit_elasticity(
    height: np.ndarray,
    force: np.ndarray,
    poc_height: float,
    poc_force: float,
    spring_constant: float,
    geometry: Literal['sphere', 'cone', 'flat'] = 'sphere',
    tip_param: float = 10e-6,
    poisson_ratio: float = 0.5,
    min_contact_points: int = 20,
) -> ElasticResult:
    """
    Fit elastic modulus from the contact region of an extend curve.

    Parameters
    ----------
    height : array
        Piezo height in meters.
    force : array
        Baseline-subtracted force in Newtons.
    poc_height : float
        Piezo height at the contact point (meters).
    poc_force : float
        Force at the contact point (Newtons).
    spring_constant : float
        Cantilever spring constant N/m.
    geometry : str
        Tip geometry: 'sphere', 'cone', 'flat'.
    tip_param : float
        Tip radius R (m) for sphere/flat; half-included angle (radians) for cone.
    poisson_ratio : float
        Sample Poisson's ratio (0.5 for incompressible).
    min_contact_points : int
        Minimum number of points in contact region to attempt fit.

    Returns
    -------
    ElasticResult
    """
    from ..preprocessing.calibration import compute_indentation

    # Compute indentation relative to contact point
    # vdeflection ≈ force / spring_constant
    vdefl_m = force / spring_constant
    poc_vdefl = poc_force / spring_constant
    delta = compute_indentation(height, vdefl_m, poc_height, poc_vdefl)

    # Select contact region: positive indentation after CP
    contact_mask = delta > 0
    if contact_mask.sum() < min_contact_points:
        return ElasticResult(
            youngs_modulus_Pa=np.nan,
            contact_point_m=poc_height,
            baseline_N=float(np.mean(force[:20])) if len(force) > 20 else 0.0,
            contact_point_force_N=poc_force,
            residual_rms=np.nan,
            r_squared=np.nan,
            geometry=geometry,
            success=False,
            message='Too few contact points',
        )

    d_fit = delta[contact_mask]
    f_fit = force[contact_mask]

    # Build Hertz-like model function
    hertz_fn = _make_hertz_fn(geometry, tip_param)

    # E_red initial guess from median force / median indentation
    median_d = np.median(d_fit)
    median_f = np.median(np.abs(f_fit))
    try:
        E_red_0 = median_f / hertz_fn(median_d, 1.0)
        E_red_0 = max(E_red_0, 1.0)
    except Exception:
        E_red_0 = 1e3

    try:
        popt, _ = curve_fit(
            hertz_fn, d_fit, f_fit,
            p0=[E_red_0],
            bounds=(0, np.inf),
            maxfev=10000,
        )
        E_red = float(popt[0])
        # Convert reduced modulus to Young's modulus
        E = 2.0 * (1.0 - poisson_ratio ** 2) * E_red

        pred = hertz_fn(d_fit, E_red)
        residuals = f_fit - pred
        rms = float(np.sqrt(np.mean(residuals ** 2)))
        ss_res = np.sum(residuals ** 2)
        ss_tot = np.sum((f_fit - f_fit.mean()) ** 2)
        r2  = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else 0.0

        baseline_N = float(np.mean(force[:max(1, int(len(force) * 0.05))]))

        return ElasticResult(
            youngs_modulus_Pa=E,
            contact_point_m=poc_height,
            baseline_N=baseline_N,
            contact_point_force_N=poc_force,
            residual_rms=rms,
            r_squared=r2,
            geometry=geometry,
            success=True,
        )

    except (RuntimeError, ValueError) as exc:
        return ElasticResult(
            youngs_modulus_Pa=np.nan,
            contact_point_m=poc_height,
            baseline_N=np.nan,
            contact_point_force_N=poc_force,
            residual_rms=np.nan,
            r_squared=np.nan,
            geometry=geometry,
            success=False,
            message=str(exc),
        )


def _make_hertz_fn(geometry: str, tip_param: float):
    """Return a function F(delta, E_red) for the given geometry."""
    if geometry == 'sphere':
        R = tip_param
        def _f(delta, E_red):
            return (4.0 / 3.0) * E_red * np.sqrt(R) * np.abs(delta) ** 1.5
    elif geometry == 'cone':
        alpha = tip_param
        def _f(delta, E_red):
            return (2.0 / np.pi) * E_red * np.tan(alpha) * np.abs(delta) ** 2
    elif geometry == 'flat':
        R = tip_param
        def _f(delta, E_red):
            return 2.0 * E_red * R * np.abs(delta)
    else:
        raise ValueError(f"Unknown tip geometry: '{geometry}'")
    return _f
