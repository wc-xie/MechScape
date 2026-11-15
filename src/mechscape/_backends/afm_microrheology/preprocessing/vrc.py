"""
Vertical Reflection Calibration (VRC).

Corrects for hydrodynamic drag and other velocity-dependent background forces
that are present when the cantilever moves in viscous fluid (cell media, water).

The drag force is approximately linear in velocity:
    F_drag(t) = b * v(t)

where b is the damping coefficient. This is estimated from the non-contact
region of the retract segment and subtracted from all segments.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np

from ..io.jpk_loader import SegmentData


@dataclass
class VRCResult:
    damping_coefficient: float   # N·s/m — estimated drag coefficient
    drag_offset: float           # constant offset component (N)
    applied: bool                # whether correction was successfully applied


def apply_vrc(
    segments: List[SegmentData],
    spring_constant: float,
    non_contact_fraction: float = 0.2,
) -> VRCResult:
    """
    Estimate and subtract hydrodynamic drag from all segments.

    The non-contact region (far from the sample) at the start of the
    first extend segment and/or end of the last retract segment is used
    to fit the linear drag F = b * v + c.

    Parameters
    ----------
    segments : list[SegmentData]
        All segments with .vdeflection (m), .height (m), .time (s) populated.
    spring_constant : float
        Cantilever spring constant in N/m (for force computation).
    non_contact_fraction : float
        Fraction of the extend start / retract end to use as non-contact region.

    Returns
    -------
    VRCResult
    """
    # Gather non-contact data from extend (beginning) and final retract (end)
    extend_segs  = [s for s in segments if s.segment_type == 'extend']
    retract_segs = [s for s in segments if s.segment_type == 'retract']

    forces_nc:     List[np.ndarray] = []
    velocities_nc: List[np.ndarray] = []

    for seg in extend_segs[:1]:  # only first extend
        if seg.vdeflection is None or seg.time is None or seg.height is None:
            continue
        n_nc = max(5, int(len(seg.time) * non_contact_fraction))
        dt = np.gradient(seg.time[:n_nc])
        dh = np.gradient(seg.height[:n_nc])
        vel = dh / np.where(dt > 0, dt, 1e-9)
        forces_nc.append(seg.vdeflection[:n_nc] * spring_constant)
        velocities_nc.append(vel)

    for seg in retract_segs[-1:]:  # only last retract
        if seg.vdeflection is None or seg.time is None or seg.height is None:
            continue
        n_nc = max(5, int(len(seg.time) * non_contact_fraction))
        dt = np.gradient(seg.time[-n_nc:])
        dh = np.gradient(seg.height[-n_nc:])
        vel = dh / np.where(dt > 0, dt, 1e-9)
        forces_nc.append(seg.vdeflection[-n_nc:] * spring_constant)
        velocities_nc.append(vel)

    if not forces_nc:
        return VRCResult(damping_coefficient=0.0, drag_offset=0.0, applied=False)

    f_all = np.concatenate(forces_nc)
    v_all = np.concatenate(velocities_nc)

    # Fit F = b * v + c
    try:
        coeffs = np.polyfit(v_all, f_all, 1)
        b = float(coeffs[0])   # damping coefficient
        c = float(coeffs[1])   # constant offset
    except Exception:
        return VRCResult(damping_coefficient=0.0, drag_offset=0.0, applied=False)

    # Apply correction to all segments
    for seg in segments:
        if seg.vdeflection is None or seg.time is None or seg.height is None:
            continue
        dt = np.gradient(seg.time)
        dh = np.gradient(seg.height)
        vel = dh / np.where(dt > 0, dt, 1e-9)
        drag_force = b * vel + c           # Newtons
        drag_deflection = drag_force / spring_constant  # meters
        seg.vdeflection = seg.vdeflection - drag_deflection

    return VRCResult(damping_coefficient=b, drag_offset=c, applied=True)
