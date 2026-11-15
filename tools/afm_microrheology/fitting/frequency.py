"""
Frequency-domain rheology from AFM modulation segments.

For each modulation segment (sinusoidal Z oscillation at frequency f),
a sine fit is performed on both force and indentation (or height) to extract:

  - Amplitude  (A_F, A_delta)
  - Phase      (phi_F, phi_delta)
  - Phase lag  Delta_phi = phi_F - phi_delta

The complex modulus is then:
  |E*| = A_F / (A_delta * contact_factor)
  E' = |E*| * cos(Delta_phi)    (storage modulus)
  E'' = |E*| * sin(Delta_phi)   (loss modulus)
  G' = E' / (2*(1 + nu))
  G'' = E'' / (2*(1 + nu))
  tan_delta = E'' / E'

Contact factor (from Hertz / Sneddon):
  sphere:    f_c = (4/3) * sqrt(R * delta_mean) * (3/2) / delta_mean  ≈ 2*sqrt(R/delta)
             More precisely for small oscillations about delta_0:
             dF/ddelta = (4/3)*E_red*sqrt(R) * (3/2)*sqrt(delta_0) = 2*E_red*sqrt(R*delta_0)
  cone:      dF/ddelta = (4/pi)*E_red*tan(alpha)*delta_0
  flat:      dF/ddelta = 2*E_red*R

So:
  E_red = A_F / (A_delta * contact_stiffness_factor)
  E = 2*(1-nu^2) * E_red

Drag correction: the viscous drag of the cantilever in fluid contributes
an additional phase shift. The drag coefficient b (N·s/m) is estimated from
the non-contact region if VRC was not applied, and the corrected phase is:
  Delta_phi_corrected = Delta_phi - arctan(b * omega / k)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from scipy.optimize import curve_fit


@dataclass
class FreqResult:
    """Frequency-dependent rheology result for one modulation segment."""
    oscillation_frequency_Hz: float

    # Sine fit results
    force_amplitude_N: float
    force_phase_deg: float
    indentation_amplitude_m: float
    indentation_phase_deg: float
    indentation_mean_m: float

    # Phase info
    phase_offset_deg: float   # VRC / drag correction applied
    phase_delta_deg: float    # force-indentation phase lag

    # Moduli
    youngs_modulus_Pa: float        # |E*|
    storage_modulus_Pa: float       # E'
    loss_modulus_Pa: float          # E''
    shear_storage_Pa: float         # G'
    shear_loss_Pa: float            # G''
    loss_tan: float                 # tan(delta) = G''/G'
    drag_correction_Pa: float       # drag-related modulus offset

    success: bool
    message: str = ''


def extract_rheology(
    time: np.ndarray,
    force: np.ndarray,
    height: np.ndarray,
    frequency_Hz: float,
    spring_constant: float,
    poc_height: float = 0.0,
    poc_vdeflection: float = 0.0,
    geometry: str = 'sphere',
    tip_param: float = 10e-6,
    poisson_ratio: float = 0.5,
    drag_coeff: float = 0.0,
    phase_offset_correction_deg: float = 0.0,
) -> FreqResult:
    """
    Extract storage (G') and loss (G'') moduli from one modulation segment.

    Parameters
    ----------
    time : array (seconds, starting at 0)
    force : array (Newtons, baseline-subtracted)
    height : array (piezo height, meters)
    frequency_Hz : float
        Oscillation frequency.
    spring_constant : float
        N/m.
    poc_height, poc_vdeflection : float
        Contact point for indentation computation.
    geometry : str
        Tip geometry.
    tip_param : float
        R or angle.
    poisson_ratio : float
    drag_coeff : float
        Viscous drag coefficient b (N·s/m) for drag correction.
    phase_offset_correction_deg : float
        Additional phase correction (e.g. from VRC calibration).

    Returns
    -------
    FreqResult
    """
    from ..preprocessing.calibration import compute_indentation

    if len(time) < 10 or frequency_Hz <= 0:
        return _nan_result(frequency_Hz)

    # Compute indentation
    vdefl = force / spring_constant
    delta = compute_indentation(height, vdefl, poc_height, poc_vdeflection)
    delta_mean = float(np.mean(delta))

    # Sine fits
    t_norm = time - time[0]
    omega = 2.0 * np.pi * frequency_Hz

    try:
        F_amp, F_phase = _sine_fit(t_norm, force, omega)
        d_amp, d_phase = _sine_fit(t_norm, delta, omega)
    except Exception as exc:
        return FreqResult(
            oscillation_frequency_Hz=frequency_Hz,
            force_amplitude_N=np.nan, force_phase_deg=np.nan,
            indentation_amplitude_m=np.nan, indentation_phase_deg=np.nan,
            indentation_mean_m=delta_mean,
            phase_offset_deg=0.0, phase_delta_deg=np.nan,
            youngs_modulus_Pa=np.nan, storage_modulus_Pa=np.nan,
            loss_modulus_Pa=np.nan, shear_storage_Pa=np.nan,
            shear_loss_Pa=np.nan, loss_tan=np.nan,
            drag_correction_Pa=np.nan,
            success=False, message=str(exc),
        )

    F_phase_deg = float(np.degrees(F_phase))
    d_phase_deg = float(np.degrees(d_phase))

    # Phase difference (force leads indentation for viscous contribution)
    phase_delta_deg = float(F_phase_deg - d_phase_deg)
    # Wrap to [-180, 180]
    phase_delta_deg = float((phase_delta_deg + 180.0) % 360.0 - 180.0)

    # Drag correction
    drag_phase_deg = 0.0
    drag_mod_Pa = 0.0
    if drag_coeff > 0:
        drag_phase_rad = float(np.arctan(drag_coeff * omega / spring_constant))
        drag_phase_deg = float(np.degrees(drag_phase_rad))
        phase_delta_deg -= drag_phase_deg
        drag_mod_Pa = _compute_drag_modulus(drag_coeff, omega, delta_mean,
                                             geometry, tip_param)

    # Apply phase offset correction
    phase_delta_deg -= phase_offset_correction_deg
    total_phase_offset = drag_phase_deg + phase_offset_correction_deg

    # Avoid division by zero
    d_amp_safe = max(abs(d_amp), 1e-15)

    # Contact stiffness factor  dF/ddelta
    ks = _contact_stiffness_factor(geometry, tip_param, delta_mean)

    # Complex modulus |E*| and components
    if ks > 0:
        E_red = float(F_amp) / (d_amp_safe * ks)
    else:
        E_red = 0.0

    phase_rad = np.radians(phase_delta_deg)
    E_star = E_red
    Ep   = E_star * np.cos(phase_rad)   # storage component of reduced modulus
    Epp  = E_star * np.sin(phase_rad)   # loss component of reduced modulus
    # Sample Young's modulus: E_s = 2*(1-ν²)*E_red
    E    = 2.0 * (1.0 - poisson_ratio ** 2) * E_star
    # Sample storage/loss: E_s' = 2*(1-ν²)*Ep, G' = E_s'/(2*(1+ν)) = (1-ν)*Ep
    factor = 1.0 - poisson_ratio   # = (1-ν²)/(1+ν)
    Gp   = Ep  * factor
    Gpp  = Epp * factor
    loss_tan = abs(Gpp / Gp) if abs(Gp) > 0 else 0.0

    return FreqResult(
        oscillation_frequency_Hz=frequency_Hz,
        force_amplitude_N=float(F_amp),
        force_phase_deg=F_phase_deg,
        indentation_amplitude_m=float(d_amp),
        indentation_phase_deg=d_phase_deg,
        indentation_mean_m=delta_mean,
        phase_offset_deg=float(total_phase_offset),
        phase_delta_deg=float(phase_delta_deg),
        youngs_modulus_Pa=float(E),
        storage_modulus_Pa=float(Ep * 2.0 * (1.0 - poisson_ratio**2)),
        loss_modulus_Pa=float(Epp * 2.0 * (1.0 - poisson_ratio**2)),
        shear_storage_Pa=float(Gp),
        shear_loss_Pa=float(Gpp),
        loss_tan=float(loss_tan),
        drag_correction_Pa=float(drag_mod_Pa),
        success=True,
    )


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _sine_fit(t: np.ndarray, y: np.ndarray, omega: float
              ) -> tuple[float, float]:
    """
    Fit y = A*sin(omega*t + phi) + C via linear regression.

    Returns (amplitude, phase_radians).
    Uses the identity: A*sin(ωt+φ) = A*cos(φ)*sin(ωt) + A*sin(φ)*cos(ωt)
    """
    # Build design matrix [sin(ωt), cos(ωt), 1]
    s = np.sin(omega * t)
    c = np.cos(omega * t)
    A_mat = np.column_stack([s, c, np.ones_like(t)])

    try:
        coeffs, _, _, _ = np.linalg.lstsq(A_mat, y, rcond=None)
    except np.linalg.LinAlgError:
        raise RuntimeError("Sine fit failed (singular matrix)")

    a, b, _ = coeffs  # y ≈ a*sin + b*cos + C
    amplitude = float(np.sqrt(a ** 2 + b ** 2))
    phase     = float(np.arctan2(b, a))   # phi: amplitude*sin(ωt + phi)

    return amplitude, phase


def _contact_stiffness_factor(geometry: str, tip_param: float,
                               delta_mean: float) -> float:
    """
    Linearised contact stiffness k_c = dF/d(delta) evaluated at delta_mean.

    sphere:  dF/ddelta = 2*E_red*sqrt(R*delta)  (= 2 * slope of sqrt-curve)
    cone:    dF/ddelta = (4/pi)*E_red*tan(alpha)*delta
    flat:    dF/ddelta = 2*E_red*R

    We extract the factor that multiplies E_red (per unit modulus).
    """
    delta_mean = max(delta_mean, 1e-12)
    if geometry == 'sphere':
        R = tip_param
        return 2.0 * np.sqrt(R * delta_mean)
    elif geometry == 'cone':
        return (4.0 / np.pi) * np.tan(tip_param) * delta_mean
    elif geometry == 'flat':
        return 2.0 * tip_param
    return 1.0


def _compute_drag_modulus(drag_coeff: float, omega: float,
                           delta_mean: float, geometry: str,
                           tip_param: float) -> float:
    """Estimate the modulus contribution from viscous drag."""
    ks = _contact_stiffness_factor(geometry, tip_param, delta_mean)
    if ks <= 0:
        return 0.0
    return float(drag_coeff * omega / ks)


def _nan_result(freq: float) -> FreqResult:
    return FreqResult(
        oscillation_frequency_Hz=freq,
        force_amplitude_N=np.nan, force_phase_deg=np.nan,
        indentation_amplitude_m=np.nan, indentation_phase_deg=np.nan,
        indentation_mean_m=np.nan,
        phase_offset_deg=0.0, phase_delta_deg=np.nan,
        youngs_modulus_Pa=np.nan, storage_modulus_Pa=np.nan,
        loss_modulus_Pa=np.nan, shear_storage_Pa=np.nan,
        shear_loss_Pa=np.nan, loss_tan=np.nan,
        drag_correction_Pa=np.nan,
        success=False, message='Insufficient data',
    )
