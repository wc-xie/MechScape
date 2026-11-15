"""
TSV export for AFM microrheology results.

Column layout matches the manually-processed output files in
omics_data/mechanomics/Standard_Samples/mi-1-L2/mi-1-L2-processed/

Column order:
  Filename, Position Index, X Position, Y Position,
  Baseline Offset [N], Contact Point Offset [m], Young's Modulus [Pa],
  Contact Point [m], Baseline [N], ResidualRMS [N],
  [Pause 1] Baseline Value [N], Decay Time [s], Amplitude [N], Start Time [s], Residual RMS [N],
  [Pause 2] Baseline Value [N], Decay Time [s], Amplitude [N], Start Time [s], Residual RMS [N],
  [Freq × 4] Oscillation Frequency [Hz], Force Amplitude [N], Force Phase [deg],
              Indentation Amplitude [m], Indentation Phase [deg], Indentation Mean [m],
              Phase Offset [deg], Phase Delta [deg], Youngs Modulus [Pa],
              Storage Modulus E' [Pa], Loss Modulus E'' [Pa],
              Shear Storage G' [Pa], Shear Loss G'' [Pa], Loss Tan, Drag Correction [Pa],
  Adhesion [N], Minimum Value [N], Minimum Position [s]
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import List, Optional
from dataclasses import fields

import numpy as np

from .fitting.creep import CreepResult
from .fitting.frequency import FreqResult


# ---------------------------------------------------------------------------
# Column definitions
# ---------------------------------------------------------------------------

_ELASTIC_COLS = [
    'Baseline Offset [N]',
    'Baseline Slope [N/m]',
    'Contact Point Offset [m]',
    "Young's Modulus [Pa]",
    'Contact Point [m]',
    'Baseline [N]',
    'ResidualRMS [N]',
]

# Pause segment 1 (with units)
_PAUSE_COLS = [
    'Baseline Value [N]',
    'Decay Time [s]',
    'Amplitude [N]',
    'Start Time [s]',
    'Residual RMS [N]',
]

# Pause segment 2 (no units — matches reference software convention)
_PAUSE_COLS_2 = [
    'Baseline Value',
    'Decay Time',
    'Amplitude',
    'Start Time',
    'Residual RMS',
]

_FREQ_COLS = [
    'Oscillation Frequency [Hz]',
    'Force Amplitude [N]',
    'Force Phase [deg]',
    'Indentation Amplitude [m]',
    'Indentation Phase [deg]',
    'Indentation Mean [m]',
    'Phase Offset [deg]',
    'Phase Delta [deg]',
    'Youngs Modulus [Pa]',
    "Storage Modulus E' [Pa]",
    "Loss Modulus E'' [Pa]",
    "Shear Storage G' [Pa]",
    "Shear Loss G'' [Pa]",
    'Loss Tan',
    'Drag Correction [Pa]',
]

_RETRACT_COLS = [
    'Adhesion [N]',
    'Minimum Value [N]',
    'Minimum Position [s]',
]

# Max number of modulation frequencies (4 in standard protocol)
_MAX_FREQ_BANDS = 4
# Max number of pause segments in output
_MAX_PAUSE_SEGS = 2


def _build_header(n_freq_bands: int = _MAX_FREQ_BANDS,
                  n_pause: int = _MAX_PAUSE_SEGS) -> List[str]:
    cols = ['Filename', 'Position Index', 'X Position', 'Y Position']
    cols += _ELASTIC_COLS
    for i in range(n_pause):
        # First pause uses unit suffixes; subsequent pauses match reference (no units)
        cols += _PAUSE_COLS if i == 0 else _PAUSE_COLS_2
    for _ in range(n_freq_bands):
        cols += _FREQ_COLS
    cols += _RETRACT_COLS
    return cols


def _nan_str(v) -> str:
    """Format a value for TSV output."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ''
    return str(v)


def _result_to_row(result, n_freq_bands: int = _MAX_FREQ_BANDS,
                   n_pause: int = _MAX_PAUSE_SEGS) -> List[str]:
    """Convert a ForceCurveResult to a list of strings."""
    row = [
        result.filename,
        str(result.position_index),
        _nan_str(result.x_pos),
        _nan_str(result.y_pos),
    ]

    # --- Elastic ---
    el = result.elastic
    if el is not None and el.success:
        baseline_offset = el.baseline_N                         # Baseline Offset [N]
        baseline_slope  = getattr(result, 'baseline_slope_Nm', 0.0)  # Baseline Slope [N/m]
        cp_offset       = el.contact_point_m                   # Contact Point Offset [m]
        youngs          = el.youngs_modulus_Pa                  # Young's Modulus [Pa]
        cp_m            = el.contact_point_m                   # Contact Point [m]
        baseline_n      = el.baseline_N                        # Baseline [N]
        rms             = el.residual_rms                      # ResidualRMS [N]
    else:
        baseline_offset = baseline_slope = cp_offset = youngs = cp_m = baseline_n = rms = np.nan

    row += [_nan_str(baseline_offset), _nan_str(baseline_slope), _nan_str(cp_offset),
            _nan_str(youngs), _nan_str(cp_m),
            _nan_str(baseline_n), _nan_str(rms)]

    # --- Pause segments (up to n_pause) ---
    for i in range(n_pause):
        if i < len(result.pause_fits):
            cr = result.pause_fits[i]
            row += [
                _nan_str(cr.baseline_value_N),
                _nan_str(cr.decay_time_s),
                _nan_str(cr.amplitude),
                _nan_str(cr.start_time_s),
                _nan_str(cr.residual_rms),
            ]
        else:
            row += [''] * len(_PAUSE_COLS)

    # --- Frequency bands (up to n_freq_bands) ---
    for i in range(n_freq_bands):
        if i < len(result.freq_results):
            fr = result.freq_results[i]
            row += [
                _nan_str(fr.oscillation_frequency_Hz),
                _nan_str(fr.force_amplitude_N),
                _nan_str(fr.force_phase_deg),
                _nan_str(fr.indentation_amplitude_m),
                _nan_str(fr.indentation_phase_deg),
                _nan_str(fr.indentation_mean_m),
                _nan_str(fr.phase_offset_deg),
                _nan_str(fr.phase_delta_deg),
                _nan_str(fr.youngs_modulus_Pa),
                _nan_str(fr.storage_modulus_Pa),
                _nan_str(fr.loss_modulus_Pa),
                _nan_str(fr.shear_storage_Pa),
                _nan_str(fr.shear_loss_Pa),
                _nan_str(fr.loss_tan),
                _nan_str(fr.drag_correction_Pa),
            ]
        else:
            row += [''] * len(_FREQ_COLS)

    # --- Retract / adhesion ---
    row += [
        _nan_str(result.adhesion_N),
        _nan_str(result.min_force_N),
        _nan_str(result.min_force_time_s),
    ]

    return row


def to_tsv(
    results: list,
    output_path: str,
    n_freq_bands: int = _MAX_FREQ_BANDS,
    n_pause: int = _MAX_PAUSE_SEGS,
) -> None:
    """
    Write analysis results to a TSV file.

    Parameters
    ----------
    results : list[ForceCurveResult]
    output_path : str
        Path to output .tsv file.
    n_freq_bands : int
        Number of frequency columns to write (default 4).
    n_pause : int
        Number of pause segment columns to write (default 2).
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    header = _build_header(n_freq_bands=n_freq_bands, n_pause=n_pause)

    with open(output_path, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.writer(fh, delimiter='\t')
        writer.writerow(header)
        for result in results:
            row = _result_to_row(result, n_freq_bands=n_freq_bands, n_pause=n_pause)
            writer.writerow(row)
