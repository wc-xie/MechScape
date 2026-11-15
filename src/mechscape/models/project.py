"""Typed HTTP and workspace contracts shared by the desktop application."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from mechscape.models.recipes import PreprocessRecipe
from mechscape.models.samples import SampleBinding


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProjectSummary(BaseModel):
    """Read-only project description; adapters may add view-specific catalog fields."""
    model_config = ConfigDict(extra="allow")
    path: str
    project_root: str = ""
    sample_id: str
    read_only: bool = True
    images: list[str] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    shapes: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    n_sites: int = 0
    registered: bool = False


class ImportInspectRequest(BaseModel):
    source_folder: Path
    sample_folder: Optional[Path] = None
    selected_modality_ids: list[str] = Field(default_factory=list, max_length=100)
    processing_mode: Literal["workflow", "jpk_tsv"] = "workflow"
    processed_dir: Optional[Path] = None
    sample_id: str = ""
    sample_manifest: str = ""
    acquisition_id: str = ""
    tiling_folder: Optional[Path] = None
    base_dir: Optional[Path] = None
    qi_folder: Optional[Path] = None
    import_qi: bool = True
    selected_collection_ids: list[str] = Field(default_factory=list)
    collection_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
    output_resolution: Literal["auto", "half", "quarter"] = "auto"
    overlap_handling: Literal["last", "first", "average"] = "last"

    @field_validator("tiling_folder", "base_dir", "qi_folder", "processed_dir", "sample_folder", mode="before")
    @classmethod
    def _blank_optional_path(cls, value: Any) -> Any:
        # Browser forms naturally submit empty strings before discovery.  A
        # Pydantic Path would otherwise turn "" into Path("."), causing the
        # packaged app's Resources directory to override automatic detection.
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ImportStartRequest(BaseModel):
    source_folder: Path
    sample_folder: Optional[Path] = None
    selected_modality_ids: list[str] = Field(default_factory=list, max_length=100)
    processing_mode: Literal["workflow", "jpk_tsv"] = "workflow"
    processed_dir: Optional[Path] = None
    sample_id: str
    sample_manifest: str = ""
    acquisition_id: str = ""
    tiling_folder: Path
    base_dir: Path
    qi_folder: Optional[Path] = None
    import_qi: bool = True
    selected_collection_ids: list[str] = Field(default_factory=list)
    collection_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
    output_resolution: Literal["auto", "half", "quarter"] = "auto"
    overlap_handling: Literal["last", "first", "average"] = "last"
    use_gpu: bool = True
    apply_rotation: bool = True
    tile_rotation_deg: Optional[float] = 270.0
    aggregate: Literal["median", "mean"] = "median"
    preprocessing_recipe: Optional[PreprocessRecipe] = None
    raw_retention: Literal["managed", "linked"] = "linked"
    preview_recipe_hash: str = ""

    @field_validator("qi_folder", "processed_dir", "sample_folder", mode="before")
    @classmethod
    def _blank_qi_path(cls, value: Any) -> Any:
        return None if isinstance(value, str) and not value.strip() else value


class SelectionGroup(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    name: str
    color: str = "#3ba795"
    niche_ids: list[str] = Field(default_factory=list)
    note: str = ""
    excluded: bool = False
    exclusion_reason: str = ""
    qc_review_id: Optional[str] = None
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)

    @field_validator("name")
    @classmethod
    def _name_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("group name cannot be empty")
        return value


class FitRequest(BaseModel):
    site_id: str
    curve_index: int = 0
    spring_constant: Optional[float] = Field(None, gt=0)
    deflection_sensitivity: Optional[float] = Field(None, gt=0)
    tip_geometry: Literal["sphere", "cone", "flat"] = "sphere"
    tip_param: float = Field(10e-6, gt=0)
    poisson_ratio: float = Field(0.5, ge=0, lt=0.5 + 1e-9)
    baseline_method: Literal["constant", "linear", "polynomial"] = "constant"
    baseline_fraction: float = Field(0.15, gt=0, le=0.5)
    cp_method: Literal["threshold", "rov", "gof"] = "gof"
    cp_n_sigma: float = Field(3.0, gt=0)
    creep_model: Literal["sls_relax", "kelvin_voigt", "maxwell", "power_law"] = "sls_relax"
    phase_offset_deg: float = Field(0.0, ge=-180, le=180)


class FitRun(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    site_id: str
    curve_index: int = 0
    status: Literal["queued", "running", "done", "failed", "cancelled"] = "done"
    active: bool = False
    config: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    source_file: str = ""
    error: Optional[str] = None
    created_at: str = Field(default_factory=utc_now)


AnalysisKind = str
_ANALYSIS_ID = re.compile(r"^[a-z][a-z0-9_]*(?:[.-][a-z][a-z0-9_]*)*$")

FeatureQuality = Literal["not_applicable", "missing", "not_assessed", "accepted", "review_required", "failed"]


class MechanicalFeature(BaseModel):
    id: str
    quantity_id: str
    definition_version: str = "1.0"
    label: str
    family: str
    unit: str
    role: Literal["measurement", "diagnostic", "context"] = "measurement"
    node_id: str
    metric: str
    model: str = ""
    control_mode: str = ""
    occurrence: int = 0
    frequency_hz: Optional[float] = None
    context: dict[str, Any] = Field(default_factory=dict)
    coverage: dict[str, int] = Field(default_factory=dict)
    collection_ids: list[str] = Field(default_factory=list)


class MechanicalFeatureSet(BaseModel):
    schema_version: str = "1.0"
    id: str
    name: str
    content_hash: str
    run_id: str
    recipe_hash: str
    engine_version: str
    extraction_version: str = "1.0"
    created_at: str = Field(default_factory=utc_now)
    n_sites: int
    features: list[MechanicalFeature]
    source_hashes: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class FeatureReference(BaseModel):
    feature_set_id: str = Field(pattern=r"^[a-f0-9]{16}$")
    feature_set_hash: str
    feature_id: str


class FeatureQuery(BaseModel):
    feature_refs: list[FeatureReference] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    collection_id: str = ""
    site_ids: Optional[list[str]] = None
    quality: list[FeatureQuality] = Field(default_factory=lambda: ["accepted", "review_required", "not_assessed"])
    frequency_hz: Optional[float] = None
    bbox: Optional[tuple[float, float, float, float]] = None
    offset: int = Field(0, ge=0)
    limit: int = Field(5000, ge=1, le=100_000)
    include_excluded: bool = False


class ForceQcRequest(BaseModel):
    mode: Literal["outlier", "pca"] = "outlier"
    query: FeatureQuery
    method: Literal["mad", "iqr", "range", "status"] = "mad"
    threshold: float = Field(3.5, gt=0, le=100, allow_inf_nan=False)
    tail: Literal["both", "low", "high"] = "both"
    lower: Optional[float] = Field(None, allow_inf_nan=False)
    upper: Optional[float] = Field(None, allow_inf_nan=False)
    scaling: Literal["robust", "standard"] = "robust"
    missing_policy: Literal["median", "complete_cases"] = "median"


class ForceQcCommit(BaseModel):
    request: ForceQcRequest
    preview_hash: str
    niche_ids: list[str] = Field(min_length=1, max_length=100_000)
    classification: Literal["statistical_outlier", "poor_fit", "glass_background", "no_contact", "other"]
    note: str = Field("", max_length=4000)
    name: str = Field("", max_length=200)


class ForceQcReview(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    group_id: str
    name: str
    classification: str
    niche_ids: list[str]
    note: str = ""
    request: ForceQcRequest
    preview_hash: str
    input_path: str
    created_at: str = Field(default_factory=utc_now)


class AnalysisRequest(BaseModel):
    kind: AnalysisKind
    name: str = ""
    channels: list[str] = Field(default_factory=list)
    group_ids: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    seed: int = 0
    feature_refs: list[FeatureReference] = Field(default_factory=list)
    site_ids: Optional[list[str]] = None
    quality: list[FeatureQuality] = Field(default_factory=lambda: ["accepted"])
    missing_policy: Literal["legacy", "complete_cases", "pairwise", "median"] = "legacy"
    preview_hash: str = ""

    @field_validator("kind")
    @classmethod
    def valid_kind(cls, value: str) -> str:
        if not _ANALYSIS_ID.fullmatch(value):
            raise ValueError("analysis kind must be a built-in name or namespaced operation id")
        return value


class AnalysisRun(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    kind: AnalysisKind
    name: str
    status: Literal["queued", "running", "done", "failed", "cancelled"] = "done"
    channels: list[str] = Field(default_factory=list)
    group_ids: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    seed: int = 0
    result: dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    created_at: str = Field(default_factory=utc_now)
    plugin_id: Optional[str] = None
    plugin_version: Optional[str] = None
    plugin_sha256: Optional[str] = None
    input_snapshot: dict[str, Any] = Field(default_factory=dict)


class ModalityTransform(BaseModel):
    id: str
    method: str
    source_coordinate_system: str
    target_coordinate_system: str
    affine: list[list[float]]
    thin_plate_spline: Optional[dict[str, Any]] = None
    source_landmarks_px: list[list[float]]
    target_landmarks_um: list[list[float]]
    residuals_um: list[float]
    rms_error_um: Optional[float] = None
    created_at: str


class ModalityLayer(BaseModel):
    id: str
    modality: str
    name: str
    element_keys: list[str] = Field(default_factory=list)
    coordinate_system: str
    unit: str = ""
    calibrated: bool = False
    source_reference: str = ""
    plugin_id: Optional[str] = None
    plugin_version: Optional[str] = None
    plugin_sha256: Optional[str] = None
    transform_ids: list[str] = Field(default_factory=list)
    transforms: list[ModalityTransform] = Field(default_factory=list)
    active_transform_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class PluginDependency(BaseModel):
    id: str
    version: str
    sha256: str


class CohortSample(BaseModel):
    project_path: str
    sample_id: str
    condition: str = "Unassigned"
    batch: str = ""
    included: bool = True
    sample_uid: str = ""
    acquisition_id: str = ""
    specimen_id: str = ""
    section_id: str = ""
    tissue: str = ""
    study_id: str = ""


class CohortManifest(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    name: str
    description: str = ""
    samples: list[CohortSample] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)


class SpatialAnnotation(BaseModel):
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=10000)
    color: str = Field(default="#d98b39", pattern=r"^#[0-9a-fA-F]{6}$")
    kind: Literal["point", "polygon"]
    frame: str = Field(min_length=1, max_length=200)
    points: list[tuple[float, float]] = Field(min_length=1, max_length=2000)
    layer_ids: list[str] = Field(default_factory=list, max_length=100)
    visible: bool = True
    locked: bool = False

    @field_validator("name")
    @classmethod
    def annotation_name(cls, value):
        if not value.strip():
            raise ValueError("Annotation name cannot be blank")
        return value.strip()

    @field_validator("layer_ids")
    @classmethod
    def annotation_layers(cls, values):
        if len(set(values)) != len(values) or any(not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value) for value in values):
            raise ValueError("Annotation modality references must be unique identifiers")
        return values

    @model_validator(mode="after")
    def annotation_geometry(self):
        import math
        if not all(math.isfinite(value) and abs(value) <= 1e12 for point in self.points for value in point):
            raise ValueError("Annotation coordinates must be finite")
        if self.frame not in {"stage_um", "registered"} and not re.fullmatch(r"source:[A-Za-z0-9_-]+", self.frame):
            raise ValueError("Unknown annotation coordinate frame")
        if self.kind == "point" and len(self.points) != 1:
            raise ValueError("Point annotations require one coordinate")
        if self.kind == "polygon":
            from shapely.geometry import Polygon
            if len(self.points) < 3:
                raise ValueError("An ROI requires at least three vertices")
            polygon = Polygon(self.points)
            if not polygon.is_valid or polygon.area <= 0:
                raise ValueError("ROI must be a non-self-intersecting polygon with positive area")
        return self


class AnnotationDocument(BaseModel):
    revision: int = Field(default=0, ge=0)
    annotations: list[SpatialAnnotation] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def unique_annotations(self):
        if len({item.id for item in self.annotations}) != len(self.annotations):
            raise ValueError("Annotation IDs must be unique")
        return self


class WorkspaceDocument(BaseModel):
    schema_version: str = "1.2"
    groups: list[SelectionGroup] = Field(default_factory=list)
    annotations: list[SpatialAnnotation] = Field(default_factory=list)
    annotation_revision: int = Field(default=0, ge=0)
    fits: list[FitRun] = Field(default_factory=list)
    analyses: list[AnalysisRun] = Field(default_factory=list)
    cohorts: list[CohortManifest] = Field(default_factory=list)
    view_state: dict[str, Any] = Field(default_factory=dict)
    enabled_plugins: list[str] = Field(default_factory=list)
    plugin_dependencies: list[PluginDependency] = Field(default_factory=list)
    modality_layers: list[ModalityLayer] = Field(default_factory=list)
    qc_reviews: list[ForceQcReview] = Field(default_factory=list)
    sample_binding: Optional[SampleBinding] = None


class CurveSeries(BaseModel):
    name: str
    x_label: str
    y_label: str
    x: list[float]
    y: list[float]


class CurveBundle(BaseModel):
    site_id: str
    source_file: str = ""
    curve_index: int = 0
    available_curves: int = 0
    available_curve_indices: list[int] = Field(default_factory=list)
    calibration: dict[str, float] = Field(default_factory=dict)
    series: list[CurveSeries] = Field(default_factory=list)
    frequency_hz: list[float] = Field(default_factory=list)
    sweeps: dict[str, list[Optional[float]]] = Field(default_factory=dict)
    fits: list[FitRun] = Field(default_factory=list)
    message: str = ""
    preprocessing: dict[str, Any] = Field(default_factory=dict)
