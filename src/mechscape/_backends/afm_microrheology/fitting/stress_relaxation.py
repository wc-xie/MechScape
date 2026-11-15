"""
Stress relaxation fitting for AFM constant-height pause segments.

In a stress relaxation experiment at constant Z displacement, the force
F(t) decays over time. The relaxation modulus is:

    G(t) = F(t) / (f_geom * delta_0)

where delta_0 is the fixed indentation and f_geom is the contact mechanics factor.

This module fits the force decay directly with a rheological model
(typically SLSStressRelaxModel or a multi-element generalised Maxwell).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..models.base import BaseRheologicalModel, FitResult


@dataclass
class StressRelaxResult:
    """Results from fitting a stress relaxation segment."""
    fit: FitResult

    # Summary values (TSV output)
    baseline_value_N: float   # final steady-state force F_inf
    decay_time_s: float       # primary relaxation time (tau)
    amplitude_N: float        # dF = F(0) - F_inf
    start_time_s: float
    residual_rms_N: float

    # Relaxation modulus (optional)
    time: Optional[np.ndarray] = None
    relaxation_modulus: Optional[np.ndarray] = None  # Pa, if geometry provided


def fit_stress_relaxation(
    time: np.ndarray,
    force: np.ndarray,
    model: BaseRheologicalModel,
    indentation_m: float = 0.0,
    geometry: str = 'sphere',
    tip_param: float = 10e-6,
    compute_modulus: bool = False,
) -> StressRelaxResult:
    """
    Fit a rheological model to a stress relaxation force-time curve.

    Parameters
    ----------
    time : array
        Time in seconds (starts at 0).
    force : array
        Force in Newtons.
    model : BaseRheologicalModel
        Model instance (e.g. SLSStressRelaxModel).
    indentation_m : float
        Fixed indentation at contact (meters). Used for G(t) computation.
    geometry : str
        Tip geometry.
    tip_param : float
        Tip parameter (R or angle).
    compute_modulus : bool
        If True, also compute relaxation modulus G(t).

    Returns
    -------
    StressRelaxResult
    """
    t_norm = time - time[0]
    start_time = float(time[0])

    result = model.fit(t_norm, force)
    params = result.params

    # Extract key values
    F_inf = float(params.get('F_inf', float(force[-1])))
    dF    = float(params.get('dF',    float(force[0] - force[-1])))
    tau   = float(params.get('tau', params.get('tau_1', params.get('tau1', np.nan))))

    G_t = None
    if compute_modulus and indentation_m > 0:
        f_geom = _geometry_factor(geometry, tip_param, indentation_m)
        if f_geom > 0:
            G_t = force / f_geom

    return StressRelaxResult(
        fit=result,
        baseline_value_N=F_inf,
        decay_time_s=tau,
        amplitude_N=dF,
        start_time_s=start_time,
        residual_rms_N=result.residual_rms if not np.isnan(result.residual_rms) else 0.0,
        time=t_norm,
        relaxation_modulus=G_t,
    )


def _geometry_factor(geometry: str, tip_param: float, indentation_m: float) -> float:
    """Geometry factor for relaxation modulus."""
    if geometry == 'sphere':
        R = tip_param
        return (4.0 / 3.0) * np.sqrt(R * max(indentation_m, 1e-12))
    elif geometry == 'cone':
        return (2.0 / np.pi) * np.tan(tip_param) * max(indentation_m, 1e-12)
    elif geometry == 'flat':
        return 2.0 * tip_param
    return 1.0
