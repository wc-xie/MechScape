"""
Creep compliance fitting for AFM pause segments.

In a creep experiment at constant force F_0, the indentation delta(t)
increases over time. The creep compliance is:

    J(t) = delta(t) / (F_0 * f_geom)

where f_geom is a geometry factor from contact mechanics:
  sphere:     f_geom = (4/3) * sqrt(R * delta_0)   (approximately)
  cone:       f_geom = (2/pi) * tan(alpha) * delta_0
  flat punch: f_geom = 2 * R

The fitted J(t) curve is then fitted with a rheological model (SLS, KV, etc.)
to extract decay time, amplitude, etc.

For the constant-height pause (stress relaxation-like), the force decays
at constant Z — see stress_relaxation.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..models.base import BaseRheologicalModel, FitResult


@dataclass
class CreepResult:
    """Results from fitting a creep/pause segment."""
    # Model fit parameters
    fit: FitResult

    # Derived summary values matching TSV output format
    baseline_value_N: float    # mean force during segment
    decay_time_s: float        # primary retardation time tau (seconds)
    amplitude: float           # amplitude of creep (compliance or force units)
    start_time_s: float        # t=0 for the segment
    residual_rms: float        # in the fitted quantity units

    # Raw arrays (optional, for plotting)
    time: Optional[np.ndarray] = None
    compliance: Optional[np.ndarray] = None


def fit_creep(
    time: np.ndarray,
    force: np.ndarray,
    height: np.ndarray,
    spring_constant: float,
    model: BaseRheologicalModel,
    poc_height: float = 0.0,
    poc_vdeflection: float = 0.0,
    geometry: str = 'sphere',
    tip_param: float = 10e-6,
    fit_compliance: bool = False,
) -> CreepResult:
    """
    Fit a rheological model to a pause/creep segment.

    Two modes are supported:
    - fit_compliance=False (default): fit the force signal F(t) directly
      (equivalent to stress relaxation at constant height).
    - fit_compliance=True: convert to creep compliance J(t) and fit.

    Parameters
    ----------
    time : array
        Time array in seconds (starts at 0).
    force : array
        Force in Newtons.
    height : array
        Piezo height in meters.
    spring_constant : float
        N/m.
    model : BaseRheologicalModel
        Model instance to fit (SLSStressRelaxModel, KelvinVoigtModel, etc.).
    poc_height, poc_vdeflection : float
        Contact point location for indentation computation.
    geometry : str
        Tip geometry (used only when fit_compliance=True).
    tip_param : float
        Tip parameter (R or angle).
    fit_compliance : bool
        If True, convert to J(t) before fitting.

    Returns
    -------
    CreepResult
    """
    baseline_N = float(np.mean(force))
    start_time = float(time[0]) if len(time) > 0 else 0.0

    if fit_compliance:
        data_to_fit = _compute_compliance(force, height, spring_constant,
                                          poc_height, poc_vdeflection,
                                          geometry, tip_param)
    else:
        data_to_fit = force

    # Normalise time to start at 0
    t_norm = time - time[0]

    result = model.fit(t_norm, data_to_fit)

    # Extract tau and amplitude from model-specific parameter names
    params = result.params
    tau = _extract_tau(params)
    amp = _extract_amplitude(params, data_to_fit)

    return CreepResult(
        fit=result,
        baseline_value_N=baseline_N,
        decay_time_s=tau,
        amplitude=amp,
        start_time_s=start_time,
        residual_rms=result.residual_rms if not np.isnan(result.residual_rms) else 0.0,
        time=t_norm,
        compliance=data_to_fit if fit_compliance else None,
    )


def _extract_tau(params: dict) -> float:
    """Find the primary time constant from any model's parameter dict."""
    for key in ('tau', 'tau_1', 'tau1'):
        if key in params:
            return float(params[key])
    return np.nan


def _extract_amplitude(params: dict, data: np.ndarray) -> float:
    """Estimate amplitude (peak-to-plateau change) from parameters or data."""
    for key in ('dF', 'J_1', 'J0', 'J_0'):
        if key in params:
            return float(params[key])
    return float(data[-1] - data[0])


def _compute_compliance(
    force: np.ndarray,
    height: np.ndarray,
    spring_constant: float,
    poc_height: float,
    poc_vdeflection: float,
    geometry: str,
    tip_param: float,
) -> np.ndarray:
    """
    Compute creep compliance J(t) from a constant-force pause segment.

    J = delta(t) / (F_0 * f_geom)
    """
    from ..preprocessing.calibration import compute_indentation
    vdefl = force / spring_constant
    delta = compute_indentation(height, vdefl, poc_height, poc_vdeflection)
    delta = np.where(delta > 0, delta, 0.0)

    F_0 = float(np.mean(force))
    if abs(F_0) < 1e-15:
        return np.zeros_like(delta)

    f_geom = _geometry_factor(geometry, tip_param, np.mean(delta))
    if abs(f_geom) < 1e-30:
        return np.zeros_like(delta)

    return delta / (F_0 * f_geom)


def _geometry_factor(geometry: str, tip_param: float, delta_mean: float) -> float:
    """Approximate geometry factor for creep compliance conversion."""
    delta_mean = max(delta_mean, 1e-12)
    if geometry == 'sphere':
        R = tip_param
        return (4.0 / 3.0) * np.sqrt(R * delta_mean)
    elif geometry == 'cone':
        alpha = tip_param
        return (2.0 / np.pi) * np.tan(alpha) * delta_mean
    elif geometry == 'flat':
        return 2.0 * tip_param
    return 1.0
