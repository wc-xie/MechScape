"""
Calibration utilities for AFM microrheology.

Converts raw vDeflection (meters, from jpk_loader) and height (meters)
into force (N) and indentation (m) using spring constant and tip geometry.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np


@dataclass
class CalibrationParams:
    """
    Cantilever and tip calibration parameters.

    Parameters
    ----------
    spring_constant : float
        Cantilever spring constant in N/m.
    deflection_sensitivity : float
        Deflection sensitivity in m/V (from the thermal noise fit).
        Used only as reference; the jpk_loader already applies it.
    tip_geometry : str
        One of 'sphere', 'cone', 'flat'.
    tip_param : float
        For 'sphere': tip radius R in meters.
        For 'cone': half-included angle in radians.
        For 'flat': punch radius R in meters.
    poisson_ratio : float
        Sample Poisson's ratio (default 0.5 for incompressible).
    """
    spring_constant: float          # N/m
    deflection_sensitivity: float   # m/V (informational)
    tip_geometry: Literal['sphere', 'cone', 'flat'] = 'sphere'
    tip_param: float = 10e-6        # R in m for sphere/flat; angle (rad) for cone
    poisson_ratio: float = 0.5


def apply_calibration(vdeflection_m: np.ndarray,
                      height_m: np.ndarray,
                      params: CalibrationParams
                      ) -> tuple[np.ndarray, np.ndarray]:
    """
    Convert calibrated vDeflection (m) and height (m) to force (N)
    and a raw cantilever position (m) suitable for contact point analysis.

    The jpk_loader already converts raw integers → metres for both channels,
    so the spring constant is all that is needed here.

    Returns
    -------
    force_N : np.ndarray
        Cantilever force in Newtons.
    height_m : np.ndarray
        Piezo height (unchanged, returned for convenience).
    """
    force_N = vdeflection_m * params.spring_constant
    return force_N, height_m


def compute_force(vdeflection_m: np.ndarray, spring_constant: float) -> np.ndarray:
    """F = k * delta (deflection in meters)."""
    return vdeflection_m * spring_constant


def compute_indentation(height_m: np.ndarray,
                        vdeflection_m: np.ndarray,
                        poc_height: float,
                        poc_deflection: float) -> np.ndarray:
    """
    Compute indentation depth from piezo height and cantilever deflection.

    For JPK force-map files the measuredHeight channel DECREASES as the tip
    approaches the surface (scanner moves down), so:

        indentation = (poc_height - height) - (vdeflection - poc_deflection)

    where:
        (poc_height - height)          > 0 after contact (height has decreased)
        (vdeflection - poc_deflection) > 0 after contact (cantilever bends more)
        indentation = piezo_displacement - cantilever_bending  ≥ 0

    Parameters
    ----------
    height_m : array
        Piezo height in meters (decreases during approach in JPK convention).
    vdeflection_m : array
        Vertical deflection in meters.
    poc_height : float
        Piezo height at the contact point (meters).
    poc_deflection : float
        Cantilever deflection at the contact point (meters).

    Returns
    -------
    indentation : array in meters (positive = into sample)
    """
    return (poc_height - height_m) - (vdeflection_m - poc_deflection)
