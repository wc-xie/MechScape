"""
Declarative, ``pydantic``-validated configuration for the pipeline stages.

Replaces the ad-hoc ``project_config`` dict + hard-coded defaults in the legacy
Tkinter tools.  A :class:`MechPipelineConfig` is what ``project.yaml`` carries
(Phase 5); each stage also accepts its own block directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

OverlapHandling = Literal["last", "first", "average"]
Resolution = Literal["auto", "half", "quarter"]


class TiltMergeConfig(BaseModel):
    """Stage 1 — merge BioAFM optical calibration tiles into one tissue image."""

    tiling_folder: Path
    overlap_handling: OverlapHandling = "last"
    use_gpu: bool = True
    apply_rotation: bool = True
    tile_rotation_deg: Optional[float] = Field(
        270.0, description="force each tile's rotation (deg); None keeps the parsed value"
    )
    output_resolution: Resolution | float = "auto"
    downsample_factors: tuple[int, ...] = (10,)
    memory_warn_gb: float = 8.0

    @field_validator("downsample_factors")
    @classmethod
    def _positive(cls, v: tuple[int, ...]) -> tuple[int, ...]:
        if any(f < 2 for f in v):
            raise ValueError("downsample factors must be >= 2")
        return v


class BuildLayerConfig(BaseModel):
    """Stage 2 — assemble the mechanomics AnnData (sites x channels)."""

    base_dir: Path
    processed_dir: Optional[Path] = Field(
        None, description="folder with mechscape._backends.afm_microrheology *_processed/*.tsv output; auto-detected if None"
    )
    run_fitting: bool = Field(
        False, description="run mechscape._backends.afm_microrheology.ForceMapPipeline inline when a TSV is missing"
    )
    aggregate: Literal["median", "mean"] = "median"
    keep_raw_curves: bool = False
    label_map: dict[str, str] = Field(default_factory=dict, description="niche_id -> label overrides")
    qi_folder: Optional[Path] = Field(
        None, description="optional high-resolution QI subtree to exclude from measurement niches"
    )

    @field_validator("base_dir")
    @classmethod
    def _exists(cls, v: Path) -> Path:
        if not v.exists():
            raise ValueError(f"base_dir does not exist: {v}")
        return v


class ImportQiConfig(BaseModel):
    """Optional stage — import high-resolution QI ROI image channels."""

    qi_folder: Path
    include_topography: bool = True
    include_processed: bool = True
    import_incomplete: bool = True

    @field_validator("qi_folder")
    @classmethod
    def _qi_folder_exists(cls, value: Path) -> Path:
        if not value.is_dir():
            raise ValueError(f"qi_folder does not exist: {value}")
        return value


class ImportScansConfig(BaseModel):
    """Import all AFM acquisition grids as general scan collections."""

    base_dir: Path
    processed_dir: Optional[Path] = None
    require_processed: bool = False
    selected_collection_ids: list[str] = Field(default_factory=list)
    collection_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
    include_topography: bool = True
    import_incomplete: bool = True
    run_fitting: bool = False

    @field_validator("base_dir")
    @classmethod
    def _scan_base_exists(cls, value: Path) -> Path:
        if not value.is_dir():
            raise ValueError(f"base_dir does not exist: {value}")
        return value

    @field_validator("processed_dir")
    @classmethod
    def _processed_exists(cls, value: Optional[Path]) -> Optional[Path]:
        if value is not None and not value.is_dir():
            raise ValueError(f"Processed TSV folder does not exist: {value}")
        return value


class RegisterConfig(BaseModel):
    """Stage 4 — align the tissue image to the measurement sites and QI ROIs."""

    method: Literal["manual", "landmark_affine", "landmark_tps", "contour_icp"] = "landmark_affine"

    # manual
    translate_um: tuple[float, float] = (0.0, 0.0)
    scale: tuple[float, float] = (1.0, 1.0)
    rotation_deg: float = 0.0

    # landmark_* : corresponding points, image pixels <-> site micrometres
    image_landmarks_px: list[tuple[float, float]] = Field(default_factory=list)
    site_landmarks_um: list[tuple[float, float]] = Field(default_factory=list)
    tps_smoothing: float = 1.0

    # contour_icp
    icp_max_iterations: int = 50
    icp_tolerance: float = 1e-4

    @field_validator("site_landmarks_um")
    @classmethod
    def _paired(cls, v, info):
        img = info.data.get("image_landmarks_px", [])
        if img and len(img) != len(v):
            raise ValueError("image_landmarks_px and site_landmarks_um must be the same length")
        return v


class MechPipelineConfig(BaseModel):
    """Full project config: metadata plus the optional stage blocks."""

    model_config = {"protected_namespaces": (), "populate_by_name": True}

    schema_version: str = "0.1"
    sample_id: str
    store_path: Path
    tilt_merge: Optional[TiltMergeConfig] = None
    import_scans: Optional[ImportScansConfig] = None
    build_layer: Optional[BuildLayerConfig] = None
    import_qi: Optional[ImportQiConfig] = None
    registration: Optional[RegisterConfig] = Field(None, alias="register")
