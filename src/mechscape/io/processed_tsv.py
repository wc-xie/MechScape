"""
Reader for the ``mechscape._backends.afm_microrheology`` per-niche processed TSV
(``tools/mechscape._backends.afm_microrheology/export.py::to_tsv`` output).

One TSV row per force curve.  For the standard single-point microrheology
protocol a niche's grid is 1x1, so there is exactly one row; larger grids are
aggregated (median / mean).  Frequency-sweep columns repeat once per modulation
segment and are pulled out into a tidy sweep table.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd


def _agg_finite(series: pd.Series, fn) -> float:
    vals = pd.to_numeric(series, errors="coerce").to_numpy(dtype="float64")
    vals = vals[np.isfinite(vals)]
    return float(fn(vals)) if vals.size else float("nan")

# Per-niche scalar channels.  The quasi-static "Young's Modulus" column is often
# empty in microrheology runs; the storage/loss/tan columns only exist inside the
# repeated frequency blocks, so the scalar is taken from the *lowest-frequency*
# block (see read_processed_tsv).  The full sweep is returned separately.
_SCALAR_MAP = {
    "Young's Modulus [Pa]": "young_modulus",
    "Young's Modulus": "young_modulus",     # quasi-static elastic fit (may be NaN)
    "Adhesion [N]": "adhesion",
    "ResidualRMS [N]": "fit_residual_rms",
    "ResidualRMS": "fit_residual_rms",
}
# canonical name -> which sweep quantity to copy into the scalar table (lowest freq)
_SWEEP_SCALARS = ("young_modulus", "storage_modulus", "loss_modulus", "loss_tangent")
_SWEEP_COLS = {
    "Oscillation Frequency [Hz]": "frequency",
    "Storage Modulus E' [Pa]": "storage_modulus",
    "Loss Modulus E'' [Pa]": "loss_modulus",
    "Loss Tan": "loss_tangent",
    "Youngs Modulus [Pa]": "young_modulus",
}
_SUFFIX = re.compile(r"\.(\d+)$")


@dataclass
class ProcessedResult:
    tsv_path: Path
    n_curves: int
    scalars: dict[str, float] = field(default_factory=dict)   # canonical channel -> value
    sweep: pd.DataFrame = field(default_factory=pd.DataFrame)  # cols: frequency, storage_modulus,...
    local_x_um: float | None = None
    local_y_um: float | None = None


def _base_name(col: str) -> str:
    return _SUFFIX.sub("", col)


def read_processed_tsv(
    path: str | Path, *, aggregate: Literal["median", "mean"] = "median"
) -> ProcessedResult:
    path = Path(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        df = pd.read_csv(path, sep="\t", encoding="latin-1")
    fn = np.median if aggregate == "median" else np.mean

    # ---- scalar summary channels ----------------------------------- #
    scalars: dict[str, float] = {}
    for raw, canon in _SCALAR_MAP.items():
        if raw in df.columns:
            val = _agg_finite(df[raw], fn)
            if np.isfinite(val) and not np.isfinite(scalars.get(canon, float("nan"))):
                scalars[canon] = val

    # ---- frequency sweep: group repeated column blocks ------------- #
    freq_cols = [c for c in df.columns if _base_name(c) == "Oscillation Frequency [Hz]"]
    rows = []
    for fc in freq_cols:
        suffix = _SUFFIX.search(fc)
        tag = suffix.group(0) if suffix else ""
        entry = {canon: _agg_finite(df[f"{raw}{tag}"], fn)
                 for raw, canon in _SWEEP_COLS.items() if f"{raw}{tag}" in df.columns}
        if np.isfinite(entry.get("frequency", float("nan"))):
            rows.append(entry)
    sweep = pd.DataFrame(rows).sort_values("frequency").reset_index(drop=True) if rows else pd.DataFrame()

    # fill scalar storage/loss/tan (and young if still missing) from the lowest freq
    if not sweep.empty:
        lo = sweep.iloc[0]
        for canon in _SWEEP_SCALARS:
            if canon in lo and np.isfinite(lo[canon]) and not np.isfinite(scalars.get(canon, float("nan"))):
                scalars[canon] = float(lo[canon])

    local_x = local_y = None
    if "X Position" in df.columns:
        local_x = _agg_finite(df["X Position"], fn) * 1e6
        local_y = _agg_finite(df["Y Position"], fn) * 1e6

    return ProcessedResult(
        tsv_path=path,
        n_curves=len(df),
        scalars=scalars,
        sweep=sweep,
        local_x_um=local_x,
        local_y_um=local_y,
    )
