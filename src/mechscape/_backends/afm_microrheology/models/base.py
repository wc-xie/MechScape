"""
Abstract base class for rheological models.

Each model implements:
  - predict(t, **params) → np.ndarray
  - initial_guess(t, data) → dict of param initial values
  - param_names: list of parameter name strings
  - bounds: tuple(lower_bounds, upper_bounds) for scipy.optimize

The fit() method is provided on the base class using scipy curve_fit.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import curve_fit


@dataclass
class FitResult:
    """Outcome of a model fit."""
    params: Dict[str, float]     # best-fit parameters
    residual_rms: float          # root-mean-squared residual
    r_squared: float             # coefficient of determination R²
    model_name: str
    success: bool
    message: str = ''


class BaseRheologicalModel(ABC):
    """Abstract base class for all rheological models."""

    @property
    @abstractmethod
    def param_names(self) -> List[str]:
        """List of parameter names in the same order as predict() expects."""
        ...

    @property
    def model_name(self) -> str:
        return self.__class__.__name__

    @abstractmethod
    def predict(self, t: np.ndarray, *args) -> np.ndarray:
        """
        Predict the observable (force or compliance) as a function of time.

        Parameters
        ----------
        t : array of time values (seconds)
        *args : model parameters in the same order as param_names
        """
        ...

    @abstractmethod
    def initial_guess(self, t: np.ndarray, data: np.ndarray) -> List[float]:
        """
        Provide sensible initial parameter estimates from the data.

        Returns
        -------
        List of initial values in the same order as param_names.
        """
        ...

    @property
    def bounds(self) -> Tuple[List[float], List[float]]:
        """
        Lower and upper bounds for each parameter.
        Default: all parameters positive.
        """
        n = len(self.param_names)
        return ([0.0] * n, [np.inf] * n)

    def fit(self,
            t: np.ndarray,
            data: np.ndarray,
            p0: Optional[List[float]] = None,
            bounds: Optional[Tuple] = None,
            maxfev: int = 5000) -> FitResult:
        """
        Fit the model to data using scipy.optimize.curve_fit.

        Parameters
        ----------
        t    : time array (seconds)
        data : measured values (force N or compliance m/N)
        p0   : initial parameter guess (uses self.initial_guess if None)
        bounds : override default bounds
        maxfev : maximum function evaluations

        Returns
        -------
        FitResult
        """
        if p0 is None:
            p0 = self.initial_guess(t, data)
        if bounds is None:
            bounds = self.bounds

        try:
            popt, _ = curve_fit(
                self.predict, t, data,
                p0=p0, bounds=bounds, maxfev=maxfev,
            )
            fitted_params = dict(zip(self.param_names, popt))

            pred = self.predict(t, *popt)
            residuals  = data - pred
            rms        = float(np.sqrt(np.mean(residuals ** 2)))
            ss_res     = np.sum(residuals ** 2)
            ss_tot     = np.sum((data - data.mean()) ** 2)
            r2         = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else 0.0

            return FitResult(
                params=fitted_params,
                residual_rms=rms,
                r_squared=r2,
                model_name=self.model_name,
                success=True,
            )

        except (RuntimeError, ValueError) as exc:
            return FitResult(
                params={k: np.nan for k in self.param_names},
                residual_rms=np.nan,
                r_squared=np.nan,
                model_name=self.model_name,
                success=False,
                message=str(exc),
            )
