"""
Baseline subtraction for AFM force curves.

The baseline is estimated from the non-contact region at the beginning
of the extend (approach) segment where force should be zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np


@dataclass
class BaselineResult:
    """Result of a baseline fit."""
    slope: float           # N/m (or N/s for time-based), zero for constant fits
    offset: float          # N — the y-intercept / mean baseline
    residual_std: float    # standard deviation of the residuals in the baseline region
    method: str


def subtract_baseline(
    force: np.ndarray,
    x: np.ndarray | None = None,
    method: Literal['constant', 'linear', 'polynomial'] = 'linear',
    region_fraction: float = 0.15,
    poly_order: int = 2,
) -> tuple[np.ndarray, BaselineResult]:
    """
    Subtract baseline from a force array.

    Parameters
    ----------
    force : array
        Force signal in Newtons.
    x : array, optional
        Independent variable (height or time). Used for linear/polynomial fits.
        Defaults to index array.
    method : str
        'constant' — subtract the mean of the baseline region.
        'linear'   — fit and subtract a line.
        'polynomial' — fit and subtract a polynomial of order `poly_order`.
    region_fraction : float
        Fraction of the array from the start to use as baseline region (default 15%).
    poly_order : int
        Polynomial order for 'polynomial' method.

    Returns
    -------
    force_corrected : np.ndarray
        Baseline-subtracted force.
    result : BaselineResult
    """
    n = len(force)
    n_base = max(2, int(n * region_fraction))
    base_region = slice(0, n_base)

    if x is None:
        x = np.arange(n, dtype=float)

    x_base = x[base_region]
    f_base = force[base_region]

    if method == 'constant':
        offset = float(np.mean(f_base))
        slope  = 0.0
        baseline = np.full_like(force, offset)

    elif method == 'linear':
        coeffs = np.polyfit(x_base, f_base, 1)
        slope  = float(coeffs[0])
        offset = float(coeffs[1])
        baseline = np.polyval(coeffs, x)

    else:  # polynomial
        coeffs = np.polyfit(x_base, f_base, poly_order)
        slope  = 0.0
        offset = float(coeffs[-1])
        baseline = np.polyval(coeffs, x)

    residuals = f_base - baseline[base_region]
    res_std = float(np.std(residuals))

    return force - baseline, BaselineResult(
        slope=slope,
        offset=offset,
        residual_std=res_std,
        method=method,
    )
