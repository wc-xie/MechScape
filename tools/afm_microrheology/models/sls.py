"""
Standard Linear Solid (SLS) models.

SLSModel — creep compliance:
    J(t) = J_inf + J_1 * (1 - exp(-t / tau_1))
    where J_inf = 1/E_inf (equilibrium compliance), J_1 ~ retardation term.

SLSStressRelaxModel — stress relaxation:
    F(t) = F_inf + dF * exp(-t / tau)
    Parameters: F_inf (N), dF (N), tau (s).
"""

from __future__ import annotations

from typing import List, Tuple

import numpy as np

from .base import BaseRheologicalModel


class SLSModel(BaseRheologicalModel):
    """
    Standard Linear Solid — creep compliance.

    J(t) = J_inf + J_1 * (1 - exp(-t / tau_1))

    param_names: ['J_inf', 'J_1', 'tau_1']
    Units: J in m/N (Pa^-1), tau_1 in seconds.
    """

    @property
    def param_names(self) -> List[str]:
        return ['J_inf', 'J_1', 'tau_1']

    def predict(self, t: np.ndarray, J_inf: float, J_1: float, tau_1: float) -> np.ndarray:
        return J_inf + J_1 * (1.0 - np.exp(-t / (tau_1 + 1e-30)))

    def initial_guess(self, t: np.ndarray, data: np.ndarray) -> List[float]:
        J_inf = float(data[0])
        J_1   = float(data[-1] - data[0])
        tau_1 = float(t[-1] / 3.0)
        return [max(J_inf, 1e-12), max(J_1, 1e-12), max(tau_1, 1e-3)]

    @property
    def bounds(self) -> Tuple[List[float], List[float]]:
        return ([0, 0, 1e-4], [np.inf, np.inf, np.inf])


class SLSStressRelaxModel(BaseRheologicalModel):
    """
    Standard Linear Solid — stress relaxation (force decay).

    F(t) = F_inf + dF * exp(-t / tau)

    param_names: ['F_inf', 'dF', 'tau']
    Units: F in Newtons, tau in seconds.
    """

    @property
    def param_names(self) -> List[str]:
        return ['F_inf', 'dF', 'tau']

    def predict(self, t: np.ndarray, F_inf: float, dF: float, tau: float) -> np.ndarray:
        return F_inf + dF * np.exp(-t / (tau + 1e-30))

    def initial_guess(self, t: np.ndarray, data: np.ndarray) -> List[float]:
        F_inf = float(data[-1])
        dF    = float(data[0] - data[-1])
        tau   = float(t[-1] / 3.0)
        return [F_inf, max(dF, 1e-12), max(tau, 1e-3)]

    @property
    def bounds(self) -> Tuple[List[float], List[float]]:
        return ([-np.inf, 0, 1e-4], [np.inf, np.inf, np.inf])
