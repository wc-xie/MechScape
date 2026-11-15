"""
Maxwell model (viscoelastic liquid).

Creep compliance:
    J(t) = 1/E_1 + t/eta

where E_1 (Pa) is the elastic modulus and eta (Pa·s) is viscosity.
This predicts steady-state flow — appropriate for viscous materials.

param_names: ['E_1', 'eta']
"""

from __future__ import annotations

from typing import List, Tuple

import numpy as np

from .base import BaseRheologicalModel


class MaxwellModel(BaseRheologicalModel):
    """
    Maxwell model creep compliance.

    J(t) = 1/E_1 + t/eta

    param_names: ['E_1', 'eta']
    """

    @property
    def param_names(self) -> List[str]:
        return ['E_1', 'eta']

    def predict(self, t: np.ndarray, E_1: float, eta: float) -> np.ndarray:
        return 1.0 / (E_1 + 1e-30) + t / (eta + 1e-30)

    def initial_guess(self, t: np.ndarray, data: np.ndarray) -> List[float]:
        # E_1 from initial compliance, eta from slope at long times
        J0  = float(data[0]) if data[0] > 0 else 1e-5
        E_1 = 1.0 / J0
        # slope ~ 1/eta
        if len(t) > 2 and t[-1] > t[0]:
            slope = (data[-1] - data[0]) / (t[-1] - t[0])
            eta   = 1.0 / max(slope, 1e-12)
        else:
            eta = E_1 * t[-1]
        return [max(E_1, 1.0), max(eta, 1.0)]

    @property
    def bounds(self) -> Tuple[List[float], List[float]]:
        return ([1.0, 1.0], [np.inf, np.inf])
