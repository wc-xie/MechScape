// Typed client for the loopback-only MechScape service.

export interface StageInfo {
  runs: number;
  latest: Record<string, unknown>;
}

export type SampleModality = "mechanomics" | "histology" | "multiplex_if" | "spatial_transcriptomics" | "spatial_metabolomics" | "single_cell";
export interface SampleAcquisition {
  id: string; name: string; modality: SampleModality; path: string;
  projects: string[]; images: string[];
  relationship: "unknown" | "same_section" | "serial_section" | "same_specimen" | "reference";
  association_basis: string; section_id: string; pixel_size_um: number | null;
  source_path?: string; project_paths?: string[]; image_paths?: string[]; available?: boolean;
}
export interface SampleManifest {
  schema_version: "1.0"; id: string; name: string; study_id: string; study_name: string;
  tissue: string; group: string; specimen_id: string; section_id: string; condition: string; notes: string;
  acquisitions: SampleAcquisition[];
}
export interface SampleBinding { manifest_path: string; dataset_root: string; acquisition_id: string; sample: SampleManifest }
export interface LibrarySample extends SampleManifest { manifest_path: string; reference_sources?: SampleAcquisition[]; project_root?: string; project_path?: string; project_acquisition_id?: string }
export interface SampleCatalog { root: string; samples: LibrarySample[]; warnings: string[] }

export interface ProjectSummary {
  key: string;
  path: string;
  project_root?: string;
  sample_id: string;
  sample_binding?: SampleBinding | null;
  read_only: boolean;
  images: string[];
  tables: string[];
  shapes: string[];
  n_sites: number;
  n_sites_with_values: number;
  channels: string[];
  mechanical_channels: string[];
  parameter_set?: MechanicalFeatureSet | null;
  microscopy_feature_channels: string[];
  channel_meta: Record<string, { quantity?: string; unit?: string; source?: string; description?: string; layer_id?: string; source_channel?: string; statistic?: string }>;
  channel_specs: ScanChannelSpec[];
  frequencies_hz: number[];
  scan_collections: ScanCollection[];
  n_scan_collections: number;
  n_scan_acquisitions: number;
  microscopy_layers: MicroscopyLayer[];
  n_microscopy_layers: number;
  interpolation_layers: InterpolationLayer[];
  n_interpolation_layers: number;
  n_qi_rois: number;
  n_qi_positioned: number;
  qi_channels: string[];
  group_count: number;
  fit_count: number;
  analysis_count: number;
  cohort_count: number;
  stages: Record<string, StageInfo>;
  registered: boolean;
  last_run: { stages: { stage: string; status: string; seconds: number }[] } | null;
  registration?: { method: string; params?: { image_landmarks_px?: number[][]; site_landmarks_um?: number[][] } } | null;
}

export interface MicroscopyLevel {
  index: number;
  width: number;
  height: number;
  downsample: number;
}

export interface MicroscopyChannel {
  index: number;
  name: string;
  color?: string | null;
}

export interface MicroscopySeries {
  index: number;
  name: string;
  axes: string;
  shape: number[];
  dtype: string;
  width: number;
  height: number;
  size_t?: number;
  size_z?: number;
  size_c?: number;
  levels: MicroscopyLevel[];
  channels: MicroscopyChannel[];
  pixel_size_x_um?: number | null;
  pixel_size_y_um?: number | null;
}

export interface MicroscopyInspection {
  path: string;
  name: string;
  format: "svs" | "ome-tiff";
  series: MicroscopySeries[];
  default_series: number;
  width: number;
  height: number;
  levels: MicroscopyLevel[];
  channels: string[];
  pixel_size_x_um: number | null;
  pixel_size_y_um: number | null;
  image_kind: "intensity" | "labels";
  is_rgb: boolean;
  warnings: string[];
  source_signature: { size: number; mtime_ns: number; header_hash: string };
}

export interface MicroscopyLayer {
  id: string;
  name: string;
  format: "svs" | "ome-tiff";
  storage_mode: "linked" | "managed";
  source_path: string;
  series: MicroscopySeries[];
  selection: { series: number; t_index: number; z_mode: "max" | "plane"; z_index: number };
  width: number;
  height: number;
  levels: MicroscopyLevel[];
  channels: string[];
  default_channel: string;
  pixel_size_x_um: number | null;
  pixel_size_y_um: number | null;
  image_kind: "intensity" | "labels";
  is_rgb?: boolean;
  registered: boolean;
  registration_revision: number;
  registration: {
    method: "manual" | "affine" | "tps" | "auto";
    affine: number[][];
    source_points_px?: number[][];
    target_points_um?: number[][];
    target_kind?: string;
    thin_plate_spline?: { type: string; src: number[][]; dst: number[][]; smoothing: number } | null;
    stale?: boolean;
    metrics?: Record<string, unknown>;
    provider_id?: string;
    algorithm_version?: string;
    selected_variant?: "affine" | "deformable";
    warnings?: string[];
  } | null;
  display_transform: {
    affine: number[][];
    thin_plate_spline?: { type: string; src: number[][]; dst: number[][]; smoothing: number } | null;
    coordinate_system: string;
  };
  feature_channels?: string[];
  features_stale: boolean;
  offline: boolean;
  source_changed: boolean;
  warnings: string[];
  tile_size: number;
  max_zoom: number;
}

export interface MicroscopyCatalog {
  version: string;
  layers: MicroscopyLayer[];
}

export interface AutoRegistrationTransform {
  affine: number[][];
  thin_plate_spline: { type: string; src: number[][]; dst: number[][]; smoothing: number } | null;
  metrics: Record<string, number>;
}

export interface AutoRegistrationCandidate {
  candidate_id: string;
  provider_id: string;
  algorithm_version: string;
  target_kind: "tissue";
  initial_registration_revision: number;
  target_revision: string;
  outcome: "candidate" | "no_change";
  baseline_metrics: Record<string, number>;
  rejected_metrics?: { affine?: Record<string, number> };
  variants: { affine?: AutoRegistrationTransform; deformable?: AutoRegistrationTransform };
  recommended_variant: "current" | "affine" | "deformable";
  warnings: string[];
}

export interface ImageMeta {
  width: number;
  height: number;
  full_width: number;
  full_height: number;
  affine: number[][];
  coordinate_system: string;
  bounds_um: { min_x: number; max_x: number; min_y: number; max_y: number };
}

export interface SiteFeature {
  type: "Feature";
  geometry: { type: "Point"; coordinates: [number, number] };
  properties: Record<string, number | string | null>;
}

export interface NichePositionEdit {
  niche_id: string;
  x: number;
  y: number;
}

export interface NichePositionResult {
  moved: number;
  niche_ids: string[];
  edited_total: number;
  max_shift_um?: number;
  mean_shift_um?: number;
  shapes_updated?: boolean;
}

export interface DeletedNiche {
  niche_id: string;
  x: number;
  y: number;
  collection_id: string;
  deleted_at: string;
}

export interface SitesCollection {
  type: "FeatureCollection";
  features: SiteFeature[];
  channels: string[];
  available_channels?: string[];
  total?: number;
  truncated?: boolean;
  frequency_hz?: number | null;
  deleted_total?: number;
  feature_context?: MechanicalFeature | null;
  value_range?: { linear: number[]; log: number[]; nonpositive: number };
}

export type FeatureQuality = "not_applicable" | "missing" | "not_assessed" | "accepted" | "review_required" | "failed";
export interface MechanicalFeature {
  id: string; quantity_id: string; definition_version: string; label: string; family: string; unit: string;
  role: "measurement" | "diagnostic" | "context"; node_id: string; metric: string; model: string;
  control_mode: string; occurrence: number; frequency_hz: number | null; context: Record<string, unknown>;
  coverage: Record<string, number>; collection_ids: string[];
}
export interface MechanicalFeatureSet {
  schema_version: string; id: string; name: string; content_hash: string; run_id: string; recipe_hash: string;
  engine_version: string; extraction_version: string; created_at: string; n_sites: number;
  features: MechanicalFeature[]; source_hashes: Record<string, string>; warnings: string[];
}
export interface FeatureReference { feature_set_id: string; feature_set_hash: string; feature_id: string }
export interface FeatureQuery {
  feature_refs?: FeatureReference[]; channels?: string[]; collection_id?: string; site_ids?: string[];
  quality?: FeatureQuality[]; frequency_hz?: number; bbox?: number[]; offset?: number; limit?: number;
  include_excluded?: boolean;
}
export interface ForceQcRequest {
  mode: "outlier" | "pca"; query: FeatureQuery; method: "mad" | "iqr" | "range" | "status";
  threshold: number; tail: "both" | "low" | "high"; lower?: number; upper?: number;
  scaling: "robust" | "standard"; missing_policy: "median" | "complete_cases";
}
export interface ForceQcPreview {
  mode: "outlier" | "pca"; population: number; preview_hash: string;
  features: Array<{id: string; label: string; unit: string}>;
  candidate_ids: string[]; reviewable_ids: string[]; unprojected_ids: string[];
  points: Array<{niche_id: string; x_um: number | null; y_um: number | null; values: Array<number | null>; quality: FeatureQuality[]; missing_count: number}>;
  scores?: Array<{niche_id: string; values: number[]}>;
  explained_variance_ratio?: number[];
  loadings?: Array<{id: string; label: string; unit: string; values: number[]}>;
  warnings: string[]; thresholds: {lower?: number | null; upper?: number | null; spread?: number};
  finite?: number; missing?: number;
}
export interface ForceQcReview {
  id: string; group_id: string; name: string; classification: string; niche_ids: string[]; note: string;
  request: ForceQcRequest; preview_hash: string; input_path: string; created_at: string;
}
export interface ParameterPreview {
  run_id: string; features: MechanicalFeature[]; content_hash: string; revision: string; n_sites: number;
}
export interface FeatureDetail {
  feature: MechanicalFeature; feature_set_id: string; feature_set_name: string; value: number | null;
  quality: FeatureQuality; origin: { run_id: string; node_id: string; record_file: string; metric_key: string; acquisition_id?: string; curve_index?: number };
  metrics: Record<string, unknown>; warnings: string[]; plots: RecipePlot[];
}
export interface FeatureSummary {
  total: number; feature_set_id: string | null;
  features: Array<{ channel: string; label: string; unit: string; n: number; missing: number;
    quality: Record<FeatureQuality, number>; mean: number | null; median: number | null; min: number | null; max: number | null;
    histogram: { counts: number[]; edges: number[] } }>;
}
export interface AnalysisInputPreview {
  input_hash: string; population: number; n_included: number; n_excluded: number; n_missing_removed: number;
  missing_policy: string; feature_refs: FeatureReference[];
  coverage: Array<{ channel: string; label: string; unit: string; eligible: number; quality: Record<FeatureQuality, number> }>;
}

export type ImageCorners = [[number, number], [number, number], [number, number], [number, number]];

export interface ScanChannelSpec {
  quantity: string;
  label: string;
  unit: string;
  frequency_dependent: boolean;
  frequencies_hz: number[];
}

export interface ScanCollection {
  id: string;
  label: string;
  source_label: string;
  method: "qi" | "microrheology" | "force_map";
  sampling_x_um: number;
  sampling_y_um: number;
  grid_x: number;
  grid_y: number;
  n_acquisitions: number;
  n_pixels: number;
  n_positioned: number;
  n_processed: number;
  channels: string[];
  dynamic_channels: string[];
  frequencies_hz: number[];
  warnings: string[];
  candidate_paths?: string[];
  include?: boolean;
}

export interface ScanImageChannel {
  key: string;
  quantity: string;
  frequency_hz: number | null;
  label: string;
  unit: string;
  index: number;
}

export interface ScanAcquisition {
  id: string;
  collection_id: string;
  timestamp: string;
  method: string;
  source_label: string;
  positioned: boolean;
  processed: boolean;
  position_um: { x: number; y: number } | null;
  size_um: { width: number; height: number };
  grid: { x: number; y: number };
  sampling_um: { x: number; y: number };
  angle_rad: number;
  reflected: boolean;
  channels: ScanImageChannel[];
  default_quantity: string;
  warnings: string[];
  corners: ImageCorners | null;
}

export interface ScanCatalog {
  schema_version: string;
  collections: ScanCollection[];
  acquisitions: ScanAcquisition[];
  channel_specs: ScanChannelSpec[];
  frequencies_hz: number[];
  warnings: string[];
  coordinate_system: string;
}

export interface ScanImageMeta {
  scan_id: string;
  collection_id: string;
  quantity: string;
  frequency_hz: number | null;
  label: string;
  unit: string;
  width: number;
  height: number;
  value_min: number;
  value_max: number;
  palette: string;
  corners: ImageCorners | null;
  coordinate_system: string;
}

export interface InterpolationMethod {
  id: "idw" | "nearest" | "gaussian";
  name: string;
  description: string;
}

export interface InterpolationProvider {
  id: string;
  name: string;
  description: string;
  version: string;
  available: boolean;
  unavailable_reason: string;
  methods: InterpolationMethod[];
  defaults: {
    method: "idw" | "nearest" | "gaussian";
    neighbors: number;
    power: number;
    pixel_size_um: number | null;
    max_distance_um: number | null;
  };
}

export interface InterpolationLayer {
  id: string;
  name: string;
  element: string;
  provider_id: string;
  algorithm_version: string;
  collection_id: string;
  collection_label: string;
  quantity: string;
  label: string;
  unit: string;
  frequency_hz: number | null;
  method: "idw" | "nearest" | "gaussian";
  pixel_size_um: number;
  width: number;
  height: number;
  bounds_um: { min_x: number; max_x: number; min_y: number; max_y: number };
  source_points: number;
  valid_pixels: number;
  coverage_fraction: number;
  parameters: {
    neighbors: number;
    power: number;
    max_distance_um: number;
    requested_pixel_size_um: number | null;
  };
  source_signature: string;
  created_at: string;
  warnings: string[];
  corners?: ImageCorners | null;
  available?: boolean;
}

export interface InterpolationCatalog {
  schema_version: string;
  layers: InterpolationLayer[];
  coordinate_system: string;
}

export interface InterpolationImageMeta {
  layer_id: string;
  name: string;
  quantity: string;
  label: string;
  unit: string;
  frequency_hz: number | null;
  method: string;
  width: number;
  height: number;
  pixel_size_um: number;
  value_min: number;
  value_max: number;
  low_percentile: number;
  high_percentile: number;
  palette: string;
  corners: ImageCorners;
  coordinate_system: string;
  coverage_fraction: number;
}

export interface QiRoi {
  id: string;
  timestamp: string;
  label: string;
  source_label: string;
  positioned: boolean;
  processed: boolean;
  position_um: { x: number; y: number } | null;
  size_um: { width: number; height: number } | null;
  corners: ImageCorners | null;
  channel_corners?: Record<string, ImageCorners>;
  channels: string[];
  default_channel: string;
  source_status: string[];
  warnings: string[];
}

export interface QiRoiCollection {
  rois: QiRoi[];
  channel_meta: Record<string, { name?: string; label?: string; unit?: string; source?: string; raw_name?: string }>;
  default_channel: string;
  warnings: string[];
  coordinate_system: string;
}

export interface QiChannelRange {
  channel: string;
  channel_label: string;
  unit: string;
  value_min: number;
  value_max: number;
  low_percentile: number;
  high_percentile: number;
  n_rois: number;
  log?: boolean;
}

/** Display settings for drawing every positioned QI map on the canvas. */
export interface QiCanvasImages {
  visible: boolean;
  channel: string;
  channelLabel: string;
  unit: string;
  opacity: number;
  palette: string;
  sharedContrast: boolean;
  log: boolean;
  range: QiChannelRange | null;
}

export interface QiImageMeta {
  roi_id: string;
  channel: string;
  channel_label: string;
  unit: string;
  width: number;
  height: number;
  value_min: number;
  value_max: number;
  low_percentile: number;
  high_percentile: number;
  palette: string;
  corners: ImageCorners | null;
  coordinate_system: string;
}

export interface SiteDetail {
  niche_id: string;
  coordinates: { x: number; y: number; coordinate_system: string };
  original_coordinates?: { x: number; y: number; coordinate_system: string } | null;
  metadata: Record<string, string | number | boolean | null>;
  values: Record<string, number | null>;
  frequency_hz?: number | null;
  neighbors: { niche_id: string; distance_um: number }[];
}

export interface SelectionGroup {
  id: string;
  name: string;
  color: string;
  niche_ids: string[];
  note: string;
  excluded: boolean;
  exclusion_reason: string;
  qc_review_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface FitRun {
  id: string;
  site_id: string;
  curve_index: number;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  active: boolean;
  config: Record<string, unknown>;
  metrics: Record<string, unknown>;
  source_file: string;
  error: string | null;
  created_at: string;
}

export interface CurveSeries {
  name: string;
  x_label: string;
  y_label: string;
  x: number[];
  y: number[];
}

export interface CurveBundle {
  site_id: string;
  source_file: string;
  curve_index: number;
  available_curves: number;
  available_curve_indices?: number[];
  calibration: Record<string, number>;
  series: CurveSeries[];
  frequency_hz: number[];
  sweeps: Record<string, Array<number | null>>;
  fits: FitRun[];
  message: string;
  preprocessing?: {run_id: string; recipe_name: string; result: {status: string; qc: string[]; nodes: Array<{node_id: string; label: string; status: string; plots: RecipePlot[]}>}};
}

export type AnalysisKind = string;

export interface AnalysisRun {
  id: string;
  kind: AnalysisKind;
  name: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  channels: string[];
  group_ids: string[];
  params: Record<string, unknown>;
  seed: number;
  result: Record<string, unknown>;
  error: string | null;
  created_at: string;
  plugin_id?: string | null;
  plugin_version?: string | null;
  plugin_sha256?: string | null;
  input_snapshot?: AnalysisInputPreview & Record<string, unknown>;
}

export interface PluginCapability {
  id: string;
  kind: "importer" | "registration" | "analysis";
  name: string;
  description: string;
  input_modalities: string[];
  parameters: Record<string, unknown>;
  output: Record<string, unknown>;
}

export interface InstalledPlugin {
  id: string;
  name: string;
  publisher: string;
  version: string;
  api_version: string;
  host_api_min: string;
  host_api_max: string;
  platforms: string[];
  capabilities: PluginCapability[];
  permissions: string[];
  package_sha256: string;
  compatible: boolean;
  execution_available: boolean;
  health: string;
  health_reason: string;
  built_in?: boolean;
}

export interface PluginCatalog {
  plugins: InstalledPlugin[];
  sandbox: { available: boolean; reason: string };
}

export interface ProjectPlugins {
  enabled: string[];
  dependencies: Array<{ id: string; version: string; sha256: string }>;
  missing: Array<{ id: string; version: string; sha256: string }>;
  sandbox: { available: boolean; reason: string };
}

export interface ModalityLayer {
  id: string;
  modality: "spatial_transcriptomics" | "spatial_metabolomics" | "multiplex_if" | "histology";
  name: string;
  element_keys: string[];
  coordinate_system: string;
  unit: string;
  calibrated: boolean;
  source_reference: string;
  plugin_id: string | null;
  plugin_version: string | null;
  transform_ids: string[];
  transforms?: ModalityTransform[];
  active_transform_id?: string | null;
  metadata: Record<string, unknown>;
}

export interface ModalityTransform {
  id: string;
  method: string;
  source_coordinate_system: string;
  target_coordinate_system: string;
  affine: number[][];
  thin_plate_spline?: {type: "thin_plate_spline"; src: number[][]; dst: number[][]; smoothing: number} | null;
  source_landmarks_px: number[][];
  target_landmarks_um: number[][];
  residuals_um: number[];
  rms_error_um: number | null;
  created_at: string;
}

export interface SpatialRegistrationPreview extends Omit<ModalityTransform, "id" | "created_at"> {
  candidate_id: string;
  residual_vectors_um: number[][];
  preview_spots?: Array<{barcode: string; x: number; y: number}>;
}

export type SpatialRegistrationRequest = {
  method: "affine" | "tps" | "similarity" | "euclidean";
  source_points_px: number[][];
  target_points_um: number[][];
  smoothing?: number;
} | { method: "manual_affine"; affine: number[][] };

export interface SpatialTranscriptomicsInspection {
  source: string;
  matrix: string;
  projection: string;
  reference_image: string | null;
  n_spots: number;
  n_genes: number;
  positioned_spots: number;
  calibrated: boolean;
  coordinate_unit: string;
  warnings: string[];
}

export interface GeneValues {
  gene_id: string;
  gene_name: string;
  unit: string;
  total_spots: number;
  spots: Array<{ barcode: string; x: number; y: number; value: number }>;
}

export interface SpatialSpot {
  barcode: string;
  x: number;
  y: number;
  total_counts?: number;
  detected_genes?: number;
  total_intensity?: number;
  detected_features?: number;
}

export interface ScilsInspection {
  source: string; name: string; coordinates: string; spectra: string;
  n_spots: number; positioned_spots: number; coordinate_unit: string; calibrated: boolean;
  spot_index_offset: number; normalization: string; warnings: string[];
}

export interface SpatialFeatureValues {
  feature_id: string; feature_name: string; unit: string; total_spots: number;
  spots: Array<{barcode: string; x: number; y: number; value: number}>;
  matched_mz?: number[];
}

export interface SpatialSpotsPage {
  coordinate_system: string;
  unit: string;
  total_spots: number;
  positioned_spots: number;
  offset: number;
  limit: number;
  spots: SpatialSpot[];
}

export interface CohortSample {
  project_path: string;
  sample_id: string;
  condition: string;
  batch: string;
  included: boolean;
  sample_uid?: string;
  acquisition_id?: string;
  specimen_id?: string;
  section_id?: string;
  tissue?: string;
  study_id?: string;
}

export interface CohortManifest {
  id: string;
  name: string;
  description: string;
  samples: CohortSample[];
  created_at: string;
  updated_at: string;
  shared_channels?: string[];
}

export interface CohortSummary {
  cohort: CohortManifest;
  shared_channels: string[];
  samples: Array<{
    sample_id: string;
    condition: string;
    batch: string;
    project_key: string;
    n_sites: number;
    medians: Record<string, number | null>;
    missing_fraction: Record<string, number | null>;
  }>;
}

export interface SpatialAnnotation {
  id: string;
  name: string;
  note: string;
  color: string;
  kind: "point" | "polygon";
  frame: string;
  points: Array<[number, number]>;
  layer_ids: string[];
  visible: boolean;
  locked: boolean;
}
export interface AnnotationDocument { revision: number; annotations: SpatialAnnotation[] }

export interface WorkspaceDocument {
  schema_version: string;
  sample_binding?: SampleBinding | null;
  groups: SelectionGroup[];
  annotations?: SpatialAnnotation[];
  annotation_revision?: number;
  fits: FitRun[];
  analyses: AnalysisRun[];
  cohorts: CohortManifest[];
  enabled_plugins?: string[];
  plugin_dependencies?: Array<{ id: string; version: string; sha256: string }>;
  modality_layers?: ModalityLayer[];
  view_state: Record<string, unknown>;
  qc_reviews?: ForceQcReview[];
}

export interface JobStatus {
  id: string;
  stage: string;
  status: "queued" | "running" | "done" | "skipped" | "failed" | "cancelled";
  metrics: Record<string, unknown>;
  error: string | null;
  cancel_requested: boolean;
  seconds: number;
}

export interface DiscoveredOmicsSource {
  id: string; name: string; modality: SampleModality; label: string; path: string;
  relationship: string; supported: boolean; reason: string; summary: string;
}

export interface SampleImportDiscovery {
  sample_folder: string; sample_name: string; sample_manifest: string; acquisition_id: string;
  mechanomics_sources: Array<{path: string; name: string}>; primary_source: string;
  modalities: DiscoveredOmicsSource[]; existing_project: string | null;
}

export interface ImportInspection {
  processing_mode: "workflow" | "jpk_tsv";
  tsv_validation: {total: number; matched: number; issues: string[]};
  source_folder: string;
  project_root: string;
  sample_id: string;
  sample_binding?: SampleBinding | null;
  destination: string;
  tiling_candidates: string[];
  tiling_folder: string;
  base_dir: string;
  processed_dir: string;
  n_tiles: number;
  canvas_px: [number, number] | null;
  estimated_gb: number | null;
  n_acquisitions: number;
  n_positioned: number;
  n_processed: number;
  n_missing_processed: number;
  scan_collections: ScanCollection[];
  n_scan_collections: number;
  n_scan_acquisitions: number;
  n_scan_pixels: number;
  n_scan_positioned: number;
  n_scan_processed: number;
  qi_candidates: string[];
  qi_folder: string;
  import_qi: boolean;
  n_qi_rois: number;
  n_qi_positioned: number;
  n_qi_processed: number;
  n_qi_unplaced: number;
  existing_state: "new" | "project" | "partial" | "conflict";
  resumable: boolean;
  warnings: string[];
  errors: string[];
  can_start: boolean;
}

export interface ImportSettings {
  sample_folder?: string;
  selected_modality_ids?: string[];
  processing_mode?: "workflow" | "jpk_tsv";
  processed_dir?: string;
  source_folder: string;
  sample_id: string;
  sample_manifest?: string;
  acquisition_id?: string;
  tiling_folder: string;
  base_dir: string;
  qi_folder: string;
  import_qi: boolean;
  selected_collection_ids: string[];
  collection_overrides: Record<string, { label?: string; method?: string }>;
  output_resolution: "auto" | "half" | "quarter";
  overlap_handling: "last" | "first" | "average";
  use_gpu: boolean;
  apply_rotation: boolean;
  tile_rotation_deg: number | null;
  aggregate: "median" | "mean";
  preprocessing_recipe?: PreprocessRecipe | null;
  raw_retention?: "managed" | "linked";
  preview_recipe_hash?: string;
}

export type PauseFitModel = "single_exponential" | "double_exponential" | "stretched_exponential" | "power_law";
export interface PauseFitOptions {
  tau_min_s?: number | null; tau_max_s?: number | null;
  beta_min?: number; beta_max?: number; alpha_min?: number; alpha_max?: number;
  power_time_reference_s?: number | null;
}
export interface RecipeNode {
  id: string;
  operation: string;
  label: string;
  parameters: Record<string, any> & {fit_model?: PauseFitModel; fit_options?: PauseFitOptions};
  segment: "extend" | "pause" | "modulation" | "retract" | "all";
  ordinal: number | null;
  position: { x: number; y: number };
}
export interface PreprocessRecipe {
  schema_version: "1.0";
  name: string;
  engine_version: "1.0.0" | "1.1.0" | "1.2.0" | "1.3.0";
  target: "native" | "jpk";
  source_hash: string;
  nodes: RecipeNode[];
  edges: Array<{source: string; target: string}>;
  vendor_properties: Record<string, string>;
}
export type RecipePlotAnnotation = { label: string; value?: number; unit?: string } & (
  {kind: "point"; x: number; y: number} |
  {kind: "range"; x_start: number; x_end: number} |
  {kind: "line"; x_start: number; y_start: number; x_end: number; y_end: number}
);
export interface RecipePlot {
  name: string; x: Array<number | null>; y: Array<number | null>;
  fitted?: Array<number | null>; residual?: Array<number | null>; x_unit: string; y_unit: string;
  annotations?: RecipePlotAnnotation[];
}
export interface RecipePreview {
  recipe_hash: string; blockers: string[]; n_acquisitions: number; n_curves: number;
  source_bytes: number; estimated_managed_bytes: number;
  acquisitions: Array<{id: string; name: string}>;
  examples: Array<{
    acquisition_id: string; source_name: string;
    calibration: {spring_constant: number; deflection_sensitivity: number};
    segments: Array<{id: number; style: string; ordinal: number; frequency_hz: number | null; samples: number; control_mode: string; control_type: string; pause_option: string}>;
    unselected_segments: number[];
    result: {curve_index: number; status: string; qc_status?: "accepted" | "review_required" | "failed"; qc: string[]; nodes: Array<{
      node_id: string; label: string; status: string; metrics: Record<string, any>; error?: string; warnings?: string[]; plots: RecipePlot[];
    }>};
  }>;
}
export interface PreprocessRun {
  id: string; status: string; completed: number; failed: number; review_required?: number; recipe: PreprocessRecipe;
  retention: "managed" | "linked"; sources: Array<{id: string; path: string; sha256: string}>;
}

const ENV_TOKEN = import.meta.env.VITE_MECHSCAPE_TOKEN ?? "";
let TOKEN = ENV_TOKEN || localStorage.getItem("mechscape_token") || "";
const API_PREFIX = import.meta.env.DEV ? "/api" : "";

if (ENV_TOKEN) {
  try {
    localStorage.setItem("mechscape_token", ENV_TOKEN);
  } catch {
    // Private browser storage is optional; Electron authenticates with an HttpOnly cookie.
  }
}

export function setToken(token: string) {
  TOKEN = token;
  try {
    localStorage.setItem("mechscape_token", token);
  } catch {
    // Ignore storage failures.
  }
}

export function getToken() {
  return TOKEN;
}

function endpoint(path: string) {
  return `${API_PREFIX}${path}`;
}

function headers(json = true): HeadersInit {
  const value: Record<string, string> = {};
  if (json) value["Content-Type"] = "application/json";
  if (TOKEN) value.Authorization = `Bearer ${TOKEN}`;
  return value;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(endpoint(path), { credentials: "include", ...init });
  if (!response.ok) {
    const body = await response.text();
    let detail = body;
    try {
      const parsed = JSON.parse(body) as { detail?: unknown };
      if (typeof parsed.detail === "string") detail = parsed.detail;
    } catch {
      // Keep non-JSON server responses verbatim.
    }
    throw new Error(`${response.status} ${response.statusText}: ${detail || "request failed"}`);
  }
  return response.json() as Promise<T>;
}

function mutation(method: "POST" | "PUT" | "DELETE", body?: unknown): RequestInit {
  return { method, headers: headers(), body: body === undefined ? undefined : JSON.stringify(body) };
}

export const api = {
  health: () => request<{ service: string; version: string; projects: string[] }>("/"),
  samples: (root = "") => request<SampleCatalog>(`/samples?root=${encodeURIComponent(root)}`, { headers: headers() }),
  createSampleCatalog: (root: string) => request<SampleCatalog>("/samples/catalog", mutation("POST", { root })),
  updateSampleMetadata: (manifest_path: string, changes: Record<string, string>) => request<SampleManifest>("/samples/metadata", mutation("PUT", { manifest_path, changes })),
  plugins: () => request<PluginCatalog>("/plugins", { headers: headers() }),
  installPlugin: (path: string) => request<InstalledPlugin>("/plugins", mutation("POST", { path })),
  removePlugin: (id: string, version: string) => request<{ removed: boolean }>(`/plugins/${encodeURIComponent(id)}/${encodeURIComponent(version)}`, mutation("DELETE")),
  projectPlugins: (key: string) => request<ProjectPlugins>(`/projects/${key}/plugins`, { headers: headers() }),
  configureProjectPlugin: (key: string, id: string, version: string, enabled: boolean) => request<{ enabled: string[] }>(`/projects/${key}/plugins/${encodeURIComponent(id)}/${encodeURIComponent(version)}`, mutation("PUT", { enabled })),
  modalities: (key: string) => request<{ layers: ModalityLayer[] }>(`/projects/${key}/modalities`, { headers: headers() }),
  inspectSpatialTranscriptomics: (key: string, path: string) => request<SpatialTranscriptomicsInspection>(`/projects/${key}/modalities/spatial-transcriptomics/inspect`, mutation("POST", { path })),
  importSpatialTranscriptomics: (key: string, path: string) => request<{ job_id: string }>(`/projects/${key}/modalities/spatial-transcriptomics`, mutation("POST", { path })),
  inspectScils: (key: string, path: string) => request<ScilsInspection>(`/projects/${key}/modalities/scils/inspect`, mutation("POST", {path})),
  importScils: (key: string, path: string) => request<{job_id: string}>(`/projects/${key}/modalities/scils`, mutation("POST", {path})),
  ionValues: (key: string, layerId: string, mz: string, tolerancePpm = 10, limit = 20000) => request<SpatialFeatureValues>(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/ion?q=${encodeURIComponent(mz)}&tolerance_ppm=${tolerancePpm}&limit=${limit}`, {headers: headers()}),
  spatialFeatureValues: async (key: string, layer: ModalityLayer, query: string, limit = 20000): Promise<SpatialFeatureValues> => {
    if (layer.modality === "spatial_metabolomics") return api.ionValues(key, layer.id, query, 10, limit);
    const result = await api.geneValues(key, layer.id, query, limit);
    return {...result, feature_id: result.gene_id, feature_name: result.gene_name};
  },
  geneValues: (key: string, layerId: string, gene: string, limit = 5000) => request<GeneValues>(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/gene?q=${encodeURIComponent(gene)}&limit=${limit}`, { headers: headers() }),
  spatialTranscriptomicsSpots: (key: string, layerId: string, offset = 0, limit = 20000, frame: "source" | "stage_um" = "source") => request<SpatialSpotsPage>(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/spots?offset=${offset}&limit=${limit}&frame=${frame}`, { headers: headers() }),
  previewSpatialRegistration: (key: string, layerId: string, body: SpatialRegistrationRequest, signal?: AbortSignal) => request<SpatialRegistrationPreview>(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/registration/preview`, { ...mutation("POST", body), signal }),
  commitSpatialRegistration: (key: string, layerId: string, candidate_id: string) => request<ModalityLayer>(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/registration/commit`, mutation("POST", { candidate_id })),
  activateSpatialRegistration: (key: string, layerId: string, transform_id: string | null) => request<ModalityLayer>(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/registration/activate`, mutation("POST", { transform_id })),
  spatialTranscriptomicsImageUrl: (key: string, layerId: string) => endpoint(`/projects/${key}/modalities/${encodeURIComponent(layerId)}/reference-image${TOKEN ? `?token=${encodeURIComponent(TOKEN)}` : ""}`),
  openProject: (body: { project_yaml?: string; store_path?: string; sample_manifest?: string; acquisition_id?: string }) =>
    request<ProjectSummary>("/projects", mutation("POST", body)),
  adoptSampleProject: (body: { store_path: string; sample_manifest: string; acquisition_id: string }) =>
    request<ProjectSummary>("/projects/adopt", mutation("POST", body)),
  openSnapshot: (body: { path: string; editable?: boolean; destination?: string }) =>
    request<ProjectSummary>("/snapshots/open", mutation("POST", body)),
  project: (key: string) => request<ProjectSummary>(`/projects/${key}`, { headers: headers() }),
  config: (key: string) => request<Record<string, unknown>>(`/projects/${key}/config`, { headers: headers() }),
  putConfig: (key: string, config: unknown) => request(`/projects/${key}/config`, mutation("PUT", config)),
  runStage: (key: string, name: string, options: { config?: unknown; force?: boolean } = {}) =>
    request<{ job_id: string }>(`/projects/${key}/stages/${name}/run`, mutation("POST", options)),
  jobs: (key: string) => request<JobStatus[]>(`/projects/${key}/jobs`, { headers: headers() }),
  job: (key: string, jobId: string) => request<JobStatus>(`/projects/${key}/jobs/${jobId}`, { headers: headers() }),
  cancelJob: (key: string, jobId: string) => request<JobStatus>(`/projects/${key}/jobs/${jobId}`, mutation("DELETE")),
  jobSocket(key: string, jobId: string): WebSocket {
    const protocol = location.protocol === "https:" ? "wss" : "ws";
    const path = `${API_PREFIX}/projects/${key}/jobs/${jobId}/ws`;
    const query = TOKEN ? `?token=${encodeURIComponent(TOKEN)}` : "";
    return new WebSocket(`${protocol}://${location.host}${path}${query}`);
  },
  imageUrl(key: string, coordinateSystem: "stage_um" | "registered") {
    const query = TOKEN ? `&token=${encodeURIComponent(TOKEN)}` : "";
    return endpoint(`/projects/${key}/image?cs=${coordinateSystem}${query}`);
  },
  async imageMeta(key: string, coordinateSystem: "stage_um" | "registered") {
    const response = await fetch(this.imageUrl(key, coordinateSystem), { headers: headers(false), credentials: "include" });
    if (!response.ok) throw new Error(await response.text());
    const meta = JSON.parse(response.headers.get("X-Image-Meta") ?? "{}") as ImageMeta;
    return { meta, url: URL.createObjectURL(await response.blob()) };
  },
  sites: (key: string, collectionId = "", frequencyHz?: number, bbox = "", channel = "", limit = 100_000) => {
    const query = new URLSearchParams();
    if (collectionId) query.set("collection_id", collectionId);
    if (frequencyHz !== undefined && !channel.startsWith("mechanomics.")) query.set("frequency_hz", String(frequencyHz));
    if (bbox) query.set("bbox", bbox);
    if (channel) query.set("channels", channel);
    if (limit !== 100_000) query.set("limit", String(limit));
    const suffix = query.size ? `?${query}` : "";
    return request<SitesCollection>(`/projects/${key}/sites${suffix}`, { headers: headers() });
  },
  scanCollections: (key: string, coordinateSystem: "stage_um" | "registered") =>
    request<ScanCatalog>(`/projects/${key}/scan-collections?cs=${coordinateSystem}`, { headers: headers() }),
  scans: (key: string, collectionId: string, coordinateSystem: "stage_um" | "registered", bbox = "") => {
    const query = new URLSearchParams({ collection_id: collectionId, cs: coordinateSystem });
    if (bbox) query.set("bbox", bbox);
    return request<{ scans: ScanAcquisition[] }>(`/projects/${key}/scans?${query}`, { headers: headers() });
  },
  scanImageUrl(key: string, scanId: string, quantity: string, coordinateSystem: "stage_um" | "registered", frequencyHz?: number, low = 2, high = 98, palette = "viridis", revision = 0) {
    const query = new URLSearchParams({ quantity, cs: coordinateSystem, low: String(low), high: String(high), palette });
    if (frequencyHz !== undefined && !quantity.startsWith("mechanomics.")) query.set("frequency_hz", String(frequencyHz));
    if (TOKEN) query.set("token", TOKEN);
    query.set("revision", String(revision));
    return endpoint(`/projects/${key}/scans/${encodeURIComponent(scanId)}/image?${query}`);
  },
  async scanImage(key: string, scanId: string, quantity: string, coordinateSystem: "stage_um" | "registered", frequencyHz?: number, low = 2, high = 98, palette = "viridis") {
    const response = await fetch(
      this.scanImageUrl(key, scanId, quantity, coordinateSystem, frequencyHz, low, high, palette),
      { headers: headers(false), credentials: "include" },
    );
    if (!response.ok) throw new Error(await response.text());
    const meta = JSON.parse(response.headers.get("X-Scan-Meta") ?? "{}") as ScanImageMeta;
    return { meta, url: URL.createObjectURL(await response.blob()) };
  },
  interpolationProviders: () =>
    request<{ providers: InterpolationProvider[] }>("/explore/interpolation/providers", { headers: headers() }),
  interpolations: (key: string, coordinateSystem: "stage_um" | "registered") =>
    request<InterpolationCatalog>(`/projects/${key}/interpolations?cs=${coordinateSystem}`, { headers: headers() }),
  createInterpolation: (key: string, body: Record<string, unknown>) =>
    request<{ job_id: string }>(`/projects/${key}/interpolations`, mutation("POST", body)),
  deleteInterpolation: (key: string, layerId: string) =>
    request<{ removed: string }>(`/projects/${key}/interpolations/${encodeURIComponent(layerId)}`, mutation("DELETE")),
  interpolationImageUrl(key: string, layerId: string, coordinateSystem: "stage_um" | "registered", low = 2, high = 98, palette = "viridis") {
    const query = new URLSearchParams({ cs: coordinateSystem, low: String(low), high: String(high), palette });
    if (TOKEN) query.set("token", TOKEN);
    return endpoint(`/projects/${key}/interpolations/${encodeURIComponent(layerId)}/image?${query}`);
  },
  async interpolationImage(key: string, layerId: string, coordinateSystem: "stage_um" | "registered", low = 2, high = 98, palette = "viridis") {
    const response = await fetch(
      this.interpolationImageUrl(key, layerId, coordinateSystem, low, high, palette),
      { headers: headers(false), credentials: "include" },
    );
    if (!response.ok) throw new Error(await response.text());
    const meta = JSON.parse(response.headers.get("X-Interpolation-Meta") ?? "{}") as InterpolationImageMeta;
    return { meta, url: URL.createObjectURL(await response.blob()) };
  },
  microscopy: (key: string) => request<MicroscopyCatalog>(`/projects/${key}/microscopy`, { headers: headers() }),
  inspectMicroscopy: (key: string, path: string) =>
    request<{ job_id: string }>(`/projects/${key}/microscopy/inspect`, mutation("POST", { path })),
  importMicroscopy: (key: string, body: Record<string, unknown>) =>
    request<{ job_id: string }>(`/projects/${key}/microscopy`, mutation("POST", body)),
  microscopyTileUrl(
    key: string,
    layerId: string,
    z: number,
    x: number,
    y: number,
    channel = "composite",
    low = 1,
    high = 99,
    palette = "viridis",
    gamma = 1,
  ) {
    const token = TOKEN ? `&token=${encodeURIComponent(TOKEN)}` : "";
    return endpoint(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}/tiles/${z}/${x}/${y}.png?channel=${encodeURIComponent(channel)}&low=${low}&high=${high}&palette=${palette}&gamma=${gamma}${token}`);
  },
  registerMicroscopy: (key: string, layerId: string, body: Record<string, unknown>) =>
    request<Record<string, number>>(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}/registration`, mutation("POST", body)),
  autoRegisterMicroscopy: (key: string, layerId: string) =>
    request<{ job_id: string }>(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}/auto-registration`, mutation("POST", { provider_id: "transmodality_mi_v1", target_kind: "tissue" })),
  applyAutoRegistration: (key: string, layerId: string, candidateId: string, variant: "affine" | "deformable") =>
    request<{ layer: MicroscopyLayer; selected_variant: string }>(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}/auto-registration/apply`, mutation("POST", { candidate_id: candidateId, variant })),
  microscopyFeatures: (key: string, layerId: string, channels: string[]) =>
    request<{ job_id: string }>(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}/features`, mutation("POST", { channels })),
  relinkMicroscopy: (key: string, layerId: string, path: string) =>
    request<MicroscopyLayer>(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}/relink`, mutation("POST", { path })),
  deleteMicroscopy: (key: string, layerId: string) =>
    request<{ removed: string }>(`/projects/${key}/microscopy/${encodeURIComponent(layerId)}`, mutation("DELETE")),
  qiRois: (key: string, coordinateSystem: "stage_um" | "registered") =>
    request<QiRoiCollection>(`/projects/${key}/qi-rois?cs=${coordinateSystem}`, { headers: headers() }),
  qiImageUrl(
    key: string,
    roiId: string,
    channel: string,
    coordinateSystem: "stage_um" | "registered",
    low = 2,
    high = 98,
    palette = "viridis",
    range?: { vmin: number; vmax: number } | null,
    log = false,
  ) {
    const tokenQuery = TOKEN ? `&token=${encodeURIComponent(TOKEN)}` : "";
    const rangeQuery = `${range ? `&vmin=${range.vmin}&vmax=${range.vmax}` : ""}${log ? "&log=true" : ""}`;
    return endpoint(`/projects/${key}/qi-rois/${encodeURIComponent(roiId)}/image?channel=${encodeURIComponent(channel)}&cs=${coordinateSystem}&low=${low}&high=${high}&palette=${palette}${rangeQuery}${tokenQuery}`);
  },
  qiRange: (key: string, channel: string, low = 2, high = 98, log = false) =>
    request<QiChannelRange>(`/projects/${key}/qi-rois/range?channel=${encodeURIComponent(channel)}&low=${low}&high=${high}${log ? "&log=true" : ""}`, { headers: headers() }),
  async qiImage(
    key: string,
    roiId: string,
    channel: string,
    coordinateSystem: "stage_um" | "registered",
    low = 2,
    high = 98,
    palette = "viridis",
  ) {
    const response = await fetch(
      this.qiImageUrl(key, roiId, channel, coordinateSystem, low, high, palette),
      { headers: headers(false), credentials: "include" },
    );
    if (!response.ok) throw new Error(await response.text());
    const meta = JSON.parse(response.headers.get("X-QI-Meta") ?? "{}") as QiImageMeta;
    return { meta, url: URL.createObjectURL(await response.blob()) };
  },
  site: (key: string, siteId: string, frequencyHz?: number) => request<SiteDetail>(`/projects/${key}/sites/${encodeURIComponent(siteId)}${frequencyHz === undefined ? "" : `?frequency_hz=${frequencyHz}`}`, { headers: headers() }),
  updateSitePositions: (key: string, positions: NichePositionEdit[], reason = "") =>
    request<NichePositionResult>(`/projects/${key}/sites/positions`, mutation("PUT", { positions, reason })),
  resetSitePositions: (key: string, nicheIds?: string[]) =>
    request<NichePositionResult>(`/projects/${key}/sites/positions/reset`, mutation("POST", { niche_ids: nicheIds ?? [] })),
  deletedSites: (key: string) =>
    request<{ niches: DeletedNiche[]; total: number }>(`/projects/${key}/sites/deleted`, { headers: headers() }),
  deleteSites: (key: string, nicheIds: string[], reason = "") =>
    request<{ deleted: number; remaining: number; archived_total: number; niche_ids: string[] }>(`/projects/${key}/sites/delete`, mutation("POST", { niche_ids: nicheIds, reason })),
  restoreSites: (key: string, nicheIds?: string[]) =>
    request<{ restored: number; archived_total: number; niche_ids: string[] }>(`/projects/${key}/sites/restore`, mutation("POST", { niche_ids: nicheIds ?? [] })),
  register: (key: string, body: {
    method: string;
    image_px?: [number, number][];
    site_um?: [number, number][];
    translate_um?: [number, number];
    rotation_deg?: number;
    tps_smoothing?: number;
  }) => request<Record<string, unknown>>(`/projects/${key}/register`, mutation("POST", body)),
  groups: (key: string) => request<SelectionGroup[]>(`/projects/${key}/groups`, { headers: headers() }),
  createGroup: (key: string, body: Partial<SelectionGroup>) => request<SelectionGroup>(`/projects/${key}/groups`, mutation("POST", body)),
  updateGroup: (key: string, id: string, body: Partial<SelectionGroup>) => request<SelectionGroup>(`/projects/${key}/groups/${id}`, mutation("PUT", body)),
  deleteGroup: (key: string, id: string) => request(`/projects/${key}/groups/${id}`, mutation("DELETE")),
  annotations: (key: string) => request<AnnotationDocument>(`/projects/${key}/annotations`, { headers: headers() }),
  saveAnnotations: (key: string, body: AnnotationDocument) => request<AnnotationDocument>(`/projects/${key}/annotations`, mutation("PUT", body)),
  workspace: (key: string) => request<WorkspaceDocument>(`/projects/${key}/workspace`, { headers: headers() }),
  saveView: (key: string, view: Record<string, unknown>) => request(`/projects/${key}/workspace/view`, mutation("PUT", view)),
  curves: (key: string, siteId: string, curveIndex?: number, savedFit = false) => {
    const query = new URLSearchParams();
    if (curveIndex !== undefined) query.set("curve_index", String(curveIndex));
    if (savedFit) query.set("include_preprocessing", "false");
    return request<CurveBundle>(`/projects/${key}/curves/${encodeURIComponent(siteId)}?${query}`, { headers: headers() });
  },
  createFit: (key: string, body: Record<string, unknown>) => request<{ job_id: string; fit_id: string }>(`/projects/${key}/fits`, mutation("POST", body)),
  activateFit: (key: string, fitId: string) => request<FitRun>(`/projects/${key}/fits/${fitId}/activate`, mutation("POST", {})),
  analyses: (key: string) => request<AnalysisRun[]>(`/projects/${key}/analyses`, { headers: headers() }),
  createAnalysis: (key: string, body: Record<string, unknown>) => request<{ job_id: string; analysis_id: string }>(`/projects/${key}/analyses`, mutation("POST", body)),
  previewAnalysis: (key: string, body: Record<string, unknown>) => request<AnalysisInputPreview>(`/projects/${key}/analyses/preview`, mutation("POST", body)),
  featureSets: (key: string) => request<{ sets: MechanicalFeatureSet[]; active_set_id: string | null; revision: string }>(`/projects/${key}/feature-sets`, { headers: headers() }),
  previewParameters: (key: string, runId: string) => request<ParameterPreview>(`/projects/${key}/preprocessing/runs/${runId}/features/preview`, mutation("POST")),
  publishParameters: (key: string, body: Record<string, unknown>) => request<{ job_id: string }>(`/projects/${key}/feature-sets`, mutation("POST", body)),
  activateParameterSet: (key: string, id: string | null, revision: string) => request<{ active_set_id: string | null; revision: string }>(`/projects/${key}/feature-sets/${id ?? "original"}/activate`, mutation("POST", { expected_revision: revision })),
  featureSummary: (key: string, body: FeatureQuery) => request<FeatureSummary>(`/projects/${key}/features/summary`, mutation("POST", body)),
  previewForceQc: (key: string, body: ForceQcRequest) => request<ForceQcPreview>(`/projects/${key}/force-qc/preview`, mutation("POST", body)),
  excludeForceQc: (key: string, body: {request: ForceQcRequest; preview_hash: string; niche_ids: string[]; classification: string; note: string; name: string}) => request<{review: ForceQcReview; group: SelectionGroup}>(`/projects/${key}/force-qc/exclusions`, mutation("POST", body)),
  featureRows: (key: string, body: FeatureQuery) => request<{ rows: Record<string, string | number | null>[]; total: number; offset: number; limit: number }>(`/projects/${key}/features/query`, mutation("POST", body)),
  featureDetail: (key: string, site: string, feature: string, setId: string) => request<FeatureDetail>(`/projects/${key}/features/${encodeURIComponent(feature)}/sites/${encodeURIComponent(site)}?feature_set_id=${setId}`, { headers: headers() }),
  async exportFeatures(key: string, body: FeatureQuery, format: "csv" | "parquet" = "csv") {
    const response = await fetch(endpoint(`/projects/${key}/features/query?format=${format}`), { credentials: "include", ...mutation("POST", body) });
    if (!response.ok) throw new Error(await response.text());
    return URL.createObjectURL(await response.blob());
  },
  cohorts: (key: string) => request<CohortManifest[]>(`/projects/${key}/cohorts`, { headers: headers() }),
  createCohort: (key: string, body: Partial<CohortManifest>) => request<CohortManifest>(`/projects/${key}/cohorts`, mutation("POST", body)),
  updateCohort: (key: string, id: string, body: Partial<CohortManifest>) => request<CohortManifest>(`/projects/${key}/cohorts/${id}`, mutation("PUT", body)),
  cohortSummary: (key: string, id: string) => request<CohortSummary>(`/projects/${key}/cohorts/${id}/summary`, { headers: headers() }),
  createSnapshot: (key: string, output: string, compact: boolean) => request<{ job_id: string }>(`/projects/${key}/snapshots`, mutation("POST", { output, compact })),
  tableExportUrl(key: string, format: "csv" | "parquet", groupId = "") {
    const token = TOKEN ? `&token=${encodeURIComponent(TOKEN)}` : "";
    return endpoint(`/projects/${key}/export/table?format=${format}&group_id=${encodeURIComponent(groupId)}${token}`);
  },
  qcUrl(key: string, stage: string) {
    const query = TOKEN ? `?token=${encodeURIComponent(TOKEN)}` : "";
    return endpoint(`/projects/${key}/qc/${stage}${query}`);
  },
  fsRoots: () => request<{ roots: { name: string; path: string }[]; sep: string }>("/fs/roots", { headers: headers() }),
  fsList: (path: string) => request<FsListing>(`/fs?path=${encodeURIComponent(path)}`, { headers: headers() }),
  discoverImport: (body: Partial<ImportSettings> & { source_folder: string }) => request<SampleImportDiscovery>("/imports/discover", mutation("POST", body)),
  importSampleModalities: (key: string, body: Partial<ImportSettings> & {source_folder: string}) => request<{job_id: string}>(`/projects/${key}/imports/modalities`, mutation("POST", body)),
  inspectImport: (body: Partial<ImportSettings> & { source_folder: string }) =>
    request<ImportInspection>("/imports/inspect", mutation("POST", body)),
  defaultRecipe: (version: "1.1.0" | "1.2.0" | "1.3.0" = "1.1.0") => request<PreprocessRecipe>(`/preprocessing/recipes/default?engine_version=${version}`, {headers: headers()}),
  inspectRecipe: (path: string) => request<{recipe: PreprocessRecipe; blockers: string[]}>("/preprocessing/recipes/inspect", mutation("POST", {path})),
  validateRecipe: (recipe: PreprocessRecipe) => request<{recipe_hash: string; blockers: string[]}>("/preprocessing/recipes/validate", mutation("POST", recipe)),
  previewRecipe: (body: {source_folder: string; recipe: PreprocessRecipe; selected_collection_ids?: string[]; acquisition_id?: string; curve_index?: number}) => request<RecipePreview>("/preprocessing/preview", mutation("POST", body)),
  previewProjectRecipe: (key: string, body: {source_folder: string; recipe: PreprocessRecipe; selected_collection_ids?: string[]; acquisition_id?: string; curve_index?: number}) => request<RecipePreview>(`/projects/${key}/preprocessing/preview`, mutation("POST", body)),
  preprocessingRuns: (key: string) => request<{runs: PreprocessRun[]; active_run: string | null}>(`/projects/${key}/preprocessing/runs`, {headers: headers()}),
  runPreprocessing: (key: string, body: {source_folder: string; recipe: PreprocessRecipe; selected_collection_ids: string[]; raw_retention: string; preview_recipe_hash: string; retry_run?: string}) => request<{job_id: string}>(`/projects/${key}/preprocessing/runs`, mutation("POST", body)),
  activatePreprocessing: (key: string, id: string) => request(`/projects/${key}/preprocessing/runs/${id}/activate`, mutation("POST", {})),
  startImport: (body: ImportSettings) =>
    request<{ job_id: string; destination: string; project_key: string }>("/imports", mutation("POST", body)),
  importStatus: (jobId: string) => request<JobStatus>(`/imports/${jobId}`, { headers: headers() }),
  cancelImport: (jobId: string) => request<JobStatus>(`/imports/${jobId}`, mutation("DELETE")),
  openFromFolder: (folder: string, options: { fresh?: boolean; quick?: boolean } = {}) => request<ProjectSummary>("/projects/from-folder", mutation("POST", { folder, ...options })),
};

export type FsKind = "dir" | "sample_project" | "zarr_store" | "tiling" | "omicslayer_yaml" | "project_yaml" | "snapshot" | "microscopy_image" | "yaml" | "file";

export interface FsEntry {
  name: string;
  path: string;
  is_dir: boolean;
  kind: FsKind;
}

export interface FsListing {
  path: string;
  parent: string | null;
  name: string;
  entries: FsEntry[];
}
