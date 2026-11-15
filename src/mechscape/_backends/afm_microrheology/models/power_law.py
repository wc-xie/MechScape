"""
Power-law rheology model.

Creep compliance:
    J(t) = J_0 * (t / t_0)^alpha

where J_0 is a reference compliance (Pa^-1), t_0 is reference time (s),
and alpha (0–1) is the power-law exponent.

alpha = 0 → purely elastic, alpha = 1 → purely viscous.

param_names: ['J_0', 'alpha', 't_0']
"""

from __future__ import annotations

from typing import List, Tuple

import numpy as np

from .base import BaseRheologicalModel


class PowerLawModel(BaseRheologicalModel):
    """
    Power-law creep compliance.

    J(t) = J_0 * (t / t_0)^alpha

    param_names: ['J_0', 'alpha', 't_0']
    """

    @property
    def param_names(self) -> List[str]:
        return ['J_0', 'alpha', 't_0']

    def predict(self, t: np.ndarray, J_0: float, alpha: float, t_0: float) -> np.ndarray:
        return J_0 * (t / (t_0 + 1e-30)) ** alpha

    def initial_guess(self, t: np.ndarray, data: np.ndarray) -> List[float]:
        # Fit log-log slope to estimate alpha
        t_safe = np.where(t > 0, t, t[t > 0][0] if np.any(t > 0) else 1e-4)
        try:
            log_t = np.log(t_safe)
            log_J = np.log(np.abs(data) + 1e-30)
            coeffs = np.polyfit(log_t, log_J, 1)
            alpha = float(np.clip(coeffs[0], 0.0, 1.0))
            J_0   = float(np.exp(coeffs[1]))
        except Exception:
            alpha = 0.2
            J_0   = float(data.mean()) if data.mean() > 0 else 1e-5

        t_0 = float(t_safe[0]) if t_safe[0] > 0 else 1e-3
        return [max(J_0, 1e-12), alpha, max(t_0, 1e-4)]

    @property
    def bounds(self) -> Tuple[List[float], List[float]]:
        return ([1e-15, 0.0, 1e-6], [np.inf, 1.0, np.inf])
