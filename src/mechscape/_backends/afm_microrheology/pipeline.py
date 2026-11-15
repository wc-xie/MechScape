"""
ForceMapPipeline — orchestrates the full AFM microrheology analysis.

Usage::

    from mechscape._backends.afm_microrheology import ForceMapPipeline, PipelineConfig

    config = PipelineConfig(
        spring_constant=0.063,
        deflection_sensitivity=18.4e-9,
        tip_geometry='sphere',
        tip_param=10e-6,
    )
    pipeline = ForceMapPipeline(config)
    results = pipeline.run('path/to/file.jpk-force-map', output_dir='output/')
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Literal, Optional

import numpy as np

from .io.jpk_loader import JPKForceMapLoader, ForceCurveData, FileMetadata, SegmentData
from .preprocessing.calibration import CalibrationParams, apply_calibration
from .preprocessing.baseline import subtract_baseline
from .preprocessing.contact_point import ContactPointDetector
from .preprocessing.vrc import apply_vrc, VRCResult
from .fitting.elasticity import fit_elasticity, ElasticResult
from .fitting.creep import fit_creep, CreepResult
from .fitting.stress_relaxation import fit_stress_relaxation, StressRelaxResult
from .fitting.frequency import extract_rheology, FreqResult
from .models import MODEL_REGISTRY, SLSStressRelaxModel
from .export import to_tsv


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class ForceCurveResult:
    """All analysis results for a single force curve."""
    # Identity
    curve_index: int
    position_index: int
    x_pos: float        # meters
    y_pos: float        # meters
    filename: str       # source file stem + curve id

    # Elastic fit
    elastic: Optional[ElasticResult] = None

    # Pause segment fits (2 pause segments in standard protocol)
    pause_fits: List[CreepResult] = field(default_factory=list)

    # Frequency rheology (one per modulation segment)
    freq_results: List[FreqResult] = field(default_factory=list)

    # Retract / adhesion
    adhesion_N: float = np.nan
    min_force_N: float = np.nan
    min_force_time_s: float = np.nan

    # Calibration values used
    spring_constant: float = np.nan
    deflection_sensitivity: float = np.nan

    # Baseline fit
    baseline_slope_Nm: float = 0.0   # N/m — zero for constant baseline

    # VRC
    vrc: Optional[VRCResult] = None


# ---------------------------------------------------------------------------
# Pipeline config
# ---------------------------------------------------------------------------

@dataclass
class PipelineConfig:
    """
    Full configuration for the analysis pipeline.

    All parameters have sensible defaults but should be overridden
    with values appropriate for your specific cantilever and sample.
    """
    # --- Calibration (override with values from thermal noise fit) ---
    spring_constant: Optional[float] = None       # N/m (None → use file metadata)
    deflection_sensitivity: Optional[float] = None  # m/V (None → use file metadata)

    # --- Tip geometry ---
    tip_geometry: Literal['sphere', 'cone', 'flat'] = 'sphere'
    tip_param: float = 10e-6     # R (m) for sphere/flat; half-angle (rad) for cone
    poisson_ratio: float = 0.5

    # --- Baseline ---
    baseline_method: Literal['constant', 'linear', 'polynomial'] = 'constant'
    baseline_fraction: float = 0.15  # fraction of extend from start

    # --- Contact point ---
    cp_method: Literal['threshold', 'rov', 'gof', 'cnn'] = 'gof'
    cp_n_sigma: float = 3.0
    cp_model_path: Optional[str] = None

    # --- VRC ---
    apply_vrc: bool = False
    vrc_non_contact_fraction: float = 0.2

    # --- Creep / stress relaxation ---
    creep_model: str = 'sls_relax'   # from MODEL_REGISTRY
    fit_compliance: bool = False     # False → fit force directly

    # --- Elasticity ---
    min_contact_points: int = 20

    # --- Modulation ---
    phase_offset_deg: float = 0.0   # external phase offset correction

    # --- Output ---
    save_tsv: bool = True
    tsv_suffix: str = ''  # appended to output filename


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

class ForceMapPipeline:
    """
    Processes all force curves in a JPK force-map file.

    The pipeline stages for each curve:
      1. Load raw data (JPKForceMapLoader)
      2. Apply calibration (spring constant, deflection sensitivity)
      3. Optional: Vertical Reflection Calibration
      4. Baseline subtraction on extend segment
      5. Contact point detection
      6. Elastic modulus fit on extend curve
      7. Creep / stress relaxation fit on pause segments
      8. Frequency-domain rheology on modulation segments
      9. Retract adhesion analysis
    """

    def __init__(self, config: Optional[PipelineConfig] = None):
        self.config = config or PipelineConfig()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(
        self,
        jpk_filepath: str,
        output_dir: Optional[str] = None,
    ) -> List[ForceCurveResult]:
        """
        Process all curves in a force-map file.

        Parameters
        ----------
        jpk_filepath : str
            Path to the .jpk-force-map file.
        output_dir : str, optional
            Directory to write TSV output. If None, TSV is not written
            (unless config.save_tsv is True, in which case same directory
            as the input file is used).

        Returns
        -------
        list[ForceCurveResult]
        """
        loader = JPKForceMapLoader()
        metadata, curves = loader.load(jpk_filepath)

        # The loader returns metres when the JPK distance conversion is
        # available and volts when it is absent.  Apply an explicit sensitivity
        # override here so uncalibrated archives can be fitted without treating
        # volts as metres.  For calibrated archives an override rescales the
        # already-converted values by the requested/measured ratio.
        target_sensitivity = self.config.deflection_sensitivity or metadata.deflection_sensitivity
        if target_sensitivity and target_sensitivity > 0:
            loaded_sensitivity = metadata.deflection_sensitivity
            scale = target_sensitivity / loaded_sensitivity if loaded_sensitivity > 0 else target_sensitivity
            if scale != 1.0:
                for curve in curves:
                    for segment in curve.segments:
                        if segment.vdeflection is not None:
                            segment.vdeflection = segment.vdeflection * scale
            metadata.deflection_sensitivity = target_sensitivity

        # Build calibration params (prefer config, fall back to file metadata)
        calib = CalibrationParams(
            spring_constant=self.config.spring_constant or metadata.spring_constant,
            deflection_sensitivity=(
                self.config.deflection_sensitivity or metadata.deflection_sensitivity
            ),
            tip_geometry=self.config.tip_geometry,
            tip_param=self.config.tip_param,
            poisson_ratio=self.config.poisson_ratio,
        )

        results: List[ForceCurveResult] = []
        for curve in curves:
            try:
                result = self.run_single(curve, calib, metadata)
                results.append(result)
            except Exception as exc:
                # Log but continue with other curves
                print(f"[!] Curve {curve.curve_index} failed: {exc}")

        # Write output TSV
        if self.config.save_tsv and results:
            out_dir = output_dir or str(Path(jpk_filepath).parent)
            tsv_path = _make_tsv_path(jpk_filepath, out_dir, self.config.tsv_suffix)
            to_tsv(results, tsv_path)
            print(f"[✓] Saved TSV: {tsv_path}")

        return results

    def run_single(
        self,
        curve: ForceCurveData,
        calib: CalibrationParams,
        metadata: FileMetadata,
    ) -> ForceCurveResult:
        """
        Process a single force curve.

        Parameters
        ----------
        curve : ForceCurveData
        calib : CalibrationParams
        metadata : FileMetadata

        Returns
        -------
        ForceCurveResult
        """
        cfg = self.config
        filename = f"{metadata.filename}_{curve.position_index}.jpk-force"

        result = ForceCurveResult(
            curve_index=curve.curve_index,
            position_index=curve.position_index,
            x_pos=curve.x_pos,
            y_pos=curve.y_pos,
            filename=filename,
            spring_constant=calib.spring_constant,
            deflection_sensitivity=calib.deflection_sensitivity,
        )

        # ---- Step 1: VRC (optional) ----
        if cfg.apply_vrc and curve.segments:
            result.vrc = apply_vrc(
                curve.segments, calib.spring_constant,
                non_contact_fraction=cfg.vrc_non_contact_fraction,
            )

        # ---- Step 2: Extend (approach) analysis ----
        ext = curve.extend
        if ext is None or ext.vdeflection is None or ext.height is None:
            return result

        force_ext, height_ext = apply_calibration(
            ext.vdeflection, ext.height, calib
        )

        # Baseline subtraction
        force_bl, bl_result = subtract_baseline(
            force_ext, x=height_ext,
            method=cfg.baseline_method,
            region_fraction=cfg.baseline_fraction,
        )
        result.baseline_slope_Nm = float(bl_result.slope)

        # Contact point
        cp_detector = ContactPointDetector(
            method=cfg.cp_method,
            tip_geometry=cfg.tip_geometry,
            tip_param=cfg.tip_param,
            n_sigma=cfg.cp_n_sigma,
            model_path=cfg.cp_model_path,
            spring_constant=calib.spring_constant,
        )
        cp = cp_detector.detect(height_ext, force_bl)

        # Elastic fit
        result.elastic = fit_elasticity(
            height=height_ext,
            force=force_bl,
            poc_height=cp.poc_height,
            poc_force=cp.poc_force,
            spring_constant=calib.spring_constant,
            geometry=cfg.tip_geometry,
            tip_param=cfg.tip_param,
            poisson_ratio=cfg.poisson_ratio,
            min_contact_points=cfg.min_contact_points,
        )

        # ---- Step 3: Pause segments ----
        creep_model_cls = MODEL_REGISTRY.get(cfg.creep_model, SLSStressRelaxModel)
        creep_model = creep_model_cls()

        # Raw (non-baseline-subtracted) vdeflection at the contact point, in metres.
        # Used for indentation computation in other segments whose force arrays are
        # also raw (not baseline-subtracted).
        poc_vdefl = float(ext.vdeflection[cp.poc_index])

        for pause_seg in curve.pause_segments:
            if pause_seg.vdeflection is None or pause_seg.time is None:
                continue
            force_p, _ = apply_calibration(pause_seg.vdeflection, pause_seg.height, calib)
            cr = fit_creep(
                time=pause_seg.time,
                force=force_p,
                height=pause_seg.height,
                spring_constant=calib.spring_constant,
                model=creep_model,
                poc_height=cp.poc_height,
                poc_vdeflection=poc_vdefl,
                geometry=cfg.tip_geometry,
                tip_param=cfg.tip_param,
                fit_compliance=cfg.fit_compliance,
            )
            result.pause_fits.append(cr)

        # ---- Step 4: Modulation segments ----
        for mod_seg in curve.modulation_segments:
            if mod_seg.vdeflection is None or mod_seg.time is None:
                continue
            if not mod_seg.modulation_frequency:
                continue

            force_m, _ = apply_calibration(mod_seg.vdeflection, mod_seg.height, calib)
            fr = extract_rheology(
                time=mod_seg.time,
                force=force_m,
                height=mod_seg.height,
                frequency_Hz=mod_seg.modulation_frequency,
                spring_constant=calib.spring_constant,
                poc_height=cp.poc_height,
                poc_vdeflection=poc_vdefl,
                geometry=cfg.tip_geometry,
                tip_param=cfg.tip_param,
                poisson_ratio=cfg.poisson_ratio,
                drag_coeff=result.vrc.damping_coefficient if result.vrc else 0.0,
                phase_offset_correction_deg=cfg.phase_offset_deg,
            )
            result.freq_results.append(fr)

        # ---- Step 5: Retract adhesion ----
        ret = curve.final_retract
        if ret is not None and ret.vdeflection is not None and ret.time is not None:
            force_r, _ = apply_calibration(ret.vdeflection, ret.height, calib)
            min_idx = int(np.argmin(force_r))
            result.adhesion_N  = float(force_r[0] - force_r[min_idx])
            result.min_force_N = float(force_r[min_idx])
            result.min_force_time_s = float(ret.time[min_idx])

        return result


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _make_tsv_path(source_path: str, out_dir: str, suffix: str) -> str:
    stem    = Path(source_path).stem
    dirname = Path(source_path).stem + '_processed'
    full_dir = Path(out_dir) / dirname
    full_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{stem}{suffix}.tsv"
    return str(full_dir / fname)
