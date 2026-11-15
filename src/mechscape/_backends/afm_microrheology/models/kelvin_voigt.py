"""
Kelvin-Voigt (KV) model (viscoelastic solid).

Creep compliance:
    J(t) = (1/E) * (1 - exp(-t/tau))

where tau = eta/E is the retardation time.

param_names: ['E', 'tau']
"""

from __future__ import annotations

from typing import List, Tuple

import numpy as np

from .base import BaseRheologicalModel


class KelvinVoigtModel(BaseRheologicalModel):
    """
    Kelvin-Voigt model creep compliance.

    J(t) = (1/E) * (1 - exp(-t/tau))

    param_names: ['E', 'tau']
    Units: E in Pa, tau in seconds.
    """

    @property
    def param_names(self) -> List[str]:
        return ['E', 'tau']

    def predict(self, t: np.ndarray, E: float, tau: float) -> np.ndarray:
        return (1.0 / (E + 1e-30)) * (1.0 - np.exp(-t / (tau + 1e-30)))

    def initial_guess(self, t: np.ndarray, data: np.ndarray) -> List[float]:
        J_eq  = float(data[-1]) if data[-1] > 0 else 1e-5
        E     = 1.0 / J_eq
        tau   = float(t[-1] / 3.0)
        return [max(E, 1.0), max(tau, 1e-3)]

    @property
    def bounds(self) -> Tuple[List[float], List[float]]:
        return ([1.0, 1e-4], [np.inf, np.inf])
