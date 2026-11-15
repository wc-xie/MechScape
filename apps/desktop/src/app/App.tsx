import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RecoveryDialog } from "../features/history/RecoveryDialog";
import {
  Activity,
  BarChart3,
  Boxes,
  ChevronDown,
  Clock3,
  Database,
  Download,
  FileArchive,
  FolderOpen,
  FlaskConical,
  History,
  Home,
  Import,
  Library,
  Layers3,
  LocateFixed,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Redo2,
  Search,
  Settings2,
  Sparkles,
  TriangleAlert,
  Undo2,
  UsersRound,
  X,
} from "lucide-react";
import {
  AnalysisRun,
  FeatureReference,
  FsEntry,
  JobStatus,
  InterpolationCatalog,
  InterpolationImageMeta,
  InterpolationLayer,
  ProjectSummary,
  ImportSettings,
  MicroscopyCatalog,
  MicroscopyLayer,
  ModalityLayer,
  SpatialSpot,
  QiImageMeta,
  QiCanvasImages,
  QiChannelRange,
  QiRoiCollection,
  ScanCatalog,
  ScanImageMeta,
  SelectionGroup,
  SitesCollection,
  WorkspaceDocument,
  api,
} from "../api/client";
import { AnalysisWorkspace, PcaProjection } from "../features/analysis/AnalysisWorkspace";
import { Canvas, LandmarkPair, SelectionMode, SelectionTool } from "../features/canvas/Canvas";
import { CohortWorkspace } from "../features/cohort/CohortWorkspace";
import { FileBrowser, PickMode } from "../features/fs/FileBrowser";
import { HistoryWorkspace } from "../features/history/HistoryWorkspace";
import { ImportWizard } from "../features/import/ImportWizard";
import { ScilsDialog } from "../features/plugins/ScilsDialog";
import { isSpatialPointLayer, spatialSourceUnit } from "../features/plugins/spatialPointLayers";
import { SampleLibrary } from "../features/samples/SampleLibrary";
import { NicheInspector } from "../features/inspector/NicheInspector";
import { DEFAULT_QI_ROTATION, QiInspector } from "../features/inspector/QiInspector";
import { ScanInspector } from "../features/inspector/ScanInspector";
import { JobCenter } from "../features/jobs/JobCenter";
import { PipelinePanel } from "../features/pipeline/PipelinePanel";
import { ResultsDrawer } from "../features/results/ResultsDrawer";
import { MechanicalFeatureBrowser } from "../features/preprocessing/MechanicalFeatures";
import { ForceCurveQc } from "../features/qc/ForceCurveQc";
import { MicroscopyImportDialog } from "../features/microscopy/MicroscopyImportDialog";
import { MicroscopyRegistrationDialog } from "../features/microscopy/MicroscopyRegistrationDialog";
import { SpatialInterpolationDialog } from "../features/explore/SpatialInterpolationDialog";
import { PluginManagerDialog } from "../features/plugins/PluginManagerDialog";
import { SpatialTranscriptomicsDialog } from "../features/plugins/SpatialTranscriptomicsDialog";
import { SelectedSpatialSpot, SpatialSpotInspector, SpatialTranscriptomicsCanvas } from "../features/plugins/SpatialTranscriptomicsCanvas";
import { SpatialTranscriptomicsRegistrationDialog } from "../features/plugins/SpatialTranscriptomicsRegistrationDialog";

type WorkspaceMode = "explore" | "process" | "analyze" | "cohort" | "history";
type CoordinateSystem = "stage_um" | "registered";
type ProjectionMode = "spatial" | "pca" | "split";
const RECENTS_KEY = "mechscape_recent_projects";

const MODES: Array<{ id: WorkspaceMode; label: string; icon: typeof Layers3 }> = [
  { id: "explore", label: "Explore", icon: Layers3 },
  { id: "process", label: "Process", icon: Activity },
  { id: "analyze", label: "Analyze", icon: BarChart3 },
  { id: "cohort", label: "Cohort", icon: UsersRound },
  { id: "history", label: "History", icon: History },
];

const EMPTY_WORKSPACE: WorkspaceDocument = {
  schema_version: "1.0", groups: [], fits: [], analyses: [], cohorts: [], view_state: {},
};

export function App() {
  const [recoveryPath, setRecoveryPath] = useState<string | null>(null);
  useEffect(() => api.onRecoveryRequired(setRecoveryPath), []);
  const [summary, setSummary] = useState<ProjectSummary | null>(null);
  const [importWizard, setImportWizard] = useState(false);
  const [sampleLibraryOpen, setSampleLibraryOpen] = useState(false);
  const [importPreset, setImportPreset] = useState<Partial<ImportSettings> | undefined>();
  const [spatialImportPath, setSpatialImportPath] = useState("");
  const [pluginsOpen, setPluginsOpen] = useState(false);
  const [spatialTranscriptomicsDialog, setSpatialTranscriptomicsDialog] = useState<ModalityLayer | "import" | null>(null);
  const [scilsDialog, setScilsDialog] = useState<ModalityLayer | "import" | null>(null);
  const [scilsImportPath, setScilsImportPath] = useState("");
  const [spatialRegistrationLayer, setSpatialRegistrationLayer] = useState<ModalityLayer | null>(null);
  const [activeSpatialLayerId, setActiveSpatialLayerId] = useState<string | null>(null);
  const [selectedSpatialSpot, setSelectedSpatialSpot] = useState<SelectedSpatialSpot | null>(null);
  const [selectedOverlayLayerId, setSelectedOverlayLayerId] = useState<string | null>(null);
  const [spatialOverlayVisibility, setSpatialOverlayVisibility] = useState<Record<string, boolean>>({});
  const [spatialOverlaySpots, setSpatialOverlaySpots] = useState<Record<string, SpatialSpot[]>>({});
  const [workspace, setWorkspace] = useState<WorkspaceDocument>(EMPTY_WORKSPACE);
  const [mode, setMode] = useState<WorkspaceMode>("explore");
  const [projection, setProjection] = useState<ProjectionMode>("spatial");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [browser, setBrowser] = useState<PickMode | null>(null);
  const [microscopyDialog, setMicroscopyDialog] = useState(false);
  const [microscopyPath, setMicroscopyPath] = useState("");
  const [microscopyRegistration, setMicroscopyRegistration] = useState<MicroscopyLayer | null>(null);
  const [microscopyVisibility, setMicroscopyVisibility] = useState<Record<string, boolean>>({});
  const [microscopyOpacity, setMicroscopyOpacity] = useState<Record<string, number>>({});
  const [microscopyChannel, setMicroscopyChannel] = useState<Record<string, string>>({});
  const [microscopyAdjustmentId, setMicroscopyAdjustmentId] = useState<string | null>(null);
  const [microscopyCatalog, setMicroscopyCatalog] = useState<MicroscopyCatalog>({ version: "1.0", layers: [] });
  const [coordSystem, setCoordSystem] = useState<CoordinateSystem>("stage_um");
  const [landmarks, setLandmarks] = useState<LandmarkPair[]>([]);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [recents, setRecents] = useState<string[]>(readRecents);
  const [sites, setSites] = useState<SitesCollection | null>(null);
  const [channel, setChannel] = useState("");
  const seenParameterSet = useRef<{ key?: string; id?: string }>({});
  useEffect(() => {
    const previous = seenParameterSet.current;
    const next = summary?.parameter_set;
    if (previous.key === summary?.key && next && previous.id !== next.id && mode === "process") {
      const feature = next.features.find(item => item.role === "measurement" && (!activeCollectionId || item.collection_ids.includes(activeCollectionId)));
      if (feature) setChannel(feature.id);
      setMode("explore");
    }
    seenParameterSet.current = { key: summary?.key, id: next?.id };
  }, [summary?.key, summary?.parameter_set?.id, mode]);
  const [scale, setScale] = useState<"linear" | "log">("linear");
  const [clip, setClip] = useState<[number, number]>([2, 98]);
  const [imageOpacity, setImageOpacity] = useState(0.78);
  const [pointSize, setPointSize] = useState(6);
  const [showImage, setShowImage] = useState(true);
  const [showSites, setShowSites] = useState(true);
  const [qiRois, setQiRois] = useState<QiRoiCollection | null>(null);
  const [showQiRois, setShowQiRois] = useState(true);
  const [selectedQi, setSelectedQi] = useState<string | null>(null);
  const [qiChannel, setQiChannel] = useState("");
  const [qiRotations, setQiRotations] = useState<Record<string, number>>({});
  const [showQiOverlay, setShowQiOverlay] = useState(false);
  const [showQiImages, setShowQiImages] = useState(true);
  const [qiImageOpacity, setQiImageOpacity] = useState(0.9);
  const [qiImagePalette, setQiImagePalette] = useState("viridis");
  const [qiSharedContrast, setQiSharedContrast] = useState(true);
  const [qiRange, setQiRange] = useState<QiChannelRange | null>(null);
  // Per-channel choice; moduli (Pa) default to log because QI maps mix kPa
  // tissue with MPa–GPa substrate and failed fits.
  const [qiLogChoice, setQiLogChoice] = useState<Record<string, boolean>>({});
  const [qiImage, setQiImage] = useState<{ meta: QiImageMeta; url: string } | null>(null);
  const [scanCatalog, setScanCatalog] = useState<ScanCatalog>({ schema_version: "", collections: [], acquisitions: [], channel_specs: [], frequencies_hz: [], warnings: [], coordinate_system: "stage_um" });
  const [activeCollectionId, setActiveCollectionId] = useState("");
  const [showScans, setShowScans] = useState(true);
  const [scanOpacity, setScanOpacity] = useState(0.88);
  const [scanPalette, setScanPalette] = useState("viridis");
  const [selectedScan, setSelectedScan] = useState<string | null>(null);
  const [scanFrequency, setScanFrequency] = useState<number | undefined>(undefined);
  const [scanImage, setScanImage] = useState<{ meta: ScanImageMeta; url: string } | null>(null);
  const [interpolationDialog, setInterpolationDialog] = useState(false);
  const [interpolationCatalog, setInterpolationCatalog] = useState<InterpolationCatalog>({ schema_version: "", layers: [], coordinate_system: "stage_um" });
  const [selectedInterpolationId, setSelectedInterpolationId] = useState<string | null>(null);
  const [showInterpolation, setShowInterpolation] = useState(false);
  const [interpolationOpacity, setInterpolationOpacity] = useState(0.72);
  const [interpolationPalette, setInterpolationPalette] = useState("viridis");
  const [interpolationImage, setInterpolationImage] = useState<{ meta: InterpolationImageMeta; url: string } | null>(null);
  const [selectionTool, setSelectionTool] = useState<SelectionTool>("click");
  const [selectionTimeline, setSelectionTimeline] = useState<string[][]>([[]]);
  const [selectionIndex, setSelectionIndex] = useState(0);
  const [selectedSite, setSelectedSite] = useState<string | null>(null);
  const [qcInspection, setQcInspection] = useState<{siteId: string; reference: FeatureReference} | null>(null);
  useEffect(() => {setQcInspection(null);}, [channel, summary?.key, summary?.parameter_set?.id]);
  useEffect(() => {setQcInspection(current => current?.siteId === selectedSite ? current : null);}, [selectedSite]);
  const [hoverSite, setHoverSite] = useState<string | null>(null);
  const [jobs, setJobs] = useState<JobStatus[]>([]);
  const [jobCenter, setJobCenter] = useState(false);
  const [exportMenu, setExportMenu] = useState(false);
  const [groupDialog, setGroupDialog] = useState(false);
  const [snapshotSource, setSnapshotSource] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const previousJobs = useRef("");
  const pendingInterpolation = useRef(false);

  const selection = useMemo(() => new Set(selectionTimeline[selectionIndex] ?? []), [selectionIndex, selectionTimeline]);
  const latestPca = useMemo(() => [...workspace.analyses].reverse().find((run) => run.kind === "pca" && run.status === "done"), [workspace.analyses]);
  const activeSpatialLayer = (workspace.modality_layers ?? []).find((layer) => layer.id === activeSpatialLayerId && isSpatialPointLayer(layer)) ?? null;
  const registeredSpatialLayers = useMemo(() => (workspace.modality_layers ?? []).filter((layer) => isSpatialPointLayer(layer) && layer.active_transform_id), [workspace.modality_layers]);
  const activeSpatialOverlays = registeredSpatialLayers.filter((layer) => spatialOverlayVisibility[layer.id] !== false).map((layer) => ({ layer, spots: spatialOverlaySpots[layer.id] ?? [] }));
  const selectedOverlayLayer = (workspace.modality_layers ?? []).find((layer) => layer.id === selectedOverlayLayerId) ?? null;

  const remember = useCallback((path: string) => {
    setRecents((current) => {
      const next = [path, ...current.filter((item) => item !== path)].slice(0, 8);
      localStorage.setItem(RECENTS_KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  const hydrate = useCallback(async (opened: ProjectSummary, recentPath = opened.project_root || opened.path) => {
    const [document, openedScanCatalog, openedInterpolationCatalog] = await Promise.all([
      api.workspace(opened.key),
      opened.n_scan_collections ? api.scanCollections(opened.key, "stage_um") : Promise.resolve(null),
      api.interpolations(opened.key, "stage_um"),
    ]);
    setSummary(opened);
    setWorkspace(document);
    const savedSpatialLayerId = String(document.view_state.active_modality_layer_id ?? "");
    setActiveSpatialLayerId((document.modality_layers ?? []).some((layer) => layer.id === savedSpatialLayerId && isSpatialPointLayer(layer)) ? savedSpatialLayerId : null);
    setSelectedSpatialSpot(null);
    setSelectedOverlayLayerId(null);
    setSpatialOverlaySpots({});
    setSpatialOverlayVisibility(typeof document.view_state.st_overlay_visibility === "object" && document.view_state.st_overlay_visibility ? document.view_state.st_overlay_visibility as Record<string, boolean> : {});
    const initialCollection = String(document.view_state.scan_collection_id ?? openedScanCatalog?.collections[0]?.id ?? "");
    setActiveCollectionId(initialCollection);
    setScanCatalog(openedScanCatalog ?? { schema_version: "", collections: [], acquisitions: [], channel_specs: [], frequencies_hz: [], warnings: [], coordinate_system: "stage_um" });
    setInterpolationCatalog(openedInterpolationCatalog);
    const savedInterpolationId = String(document.view_state.interpolation_layer_id ?? "");
    const initialInterpolation = openedInterpolationCatalog.layers.find((item) => item.id === savedInterpolationId)?.id
      ?? openedInterpolationCatalog.layers.at(-1)?.id ?? null;
    setSelectedInterpolationId(initialInterpolation);
    setShowInterpolation(Boolean(initialInterpolation && document.view_state.show_interpolation === true));
    const savedInterpolationOpacity = Number(document.view_state.interpolation_opacity);
    setInterpolationOpacity(Number.isFinite(savedInterpolationOpacity) ? Math.min(1, Math.max(0, savedInterpolationOpacity)) : 0.72);
    setInterpolationPalette(["viridis", "cividis", "magma", "gray"].includes(String(document.view_state.interpolation_palette)) ? String(document.view_state.interpolation_palette) : "viridis");
    setInterpolationImage(null);
    setSites(opened.n_scan_collections ? null : await api.sites(opened.key));
    setChannel(String(document.view_state.channel ?? openedScanCatalog?.collections.find((item) => item.id === initialCollection)?.channels[0] ?? opened.channels[0] ?? ""));
    const savedFrequency = Number(document.view_state.scan_frequency_hz);
    setScanFrequency(Number.isFinite(savedFrequency) ? savedFrequency : openedScanCatalog?.collections.find((item) => item.id === initialCollection)?.frequencies_hz[0]);
    setScale(document.view_state.scale === "log" ? "log" : "linear");
    setCoordSystem(document.view_state.coord_system === "registered" && opened.registered ? "registered" : "stage_um");
    setProjection((["spatial", "pca", "split"].includes(String(document.view_state.projection)) ? document.view_state.projection : "spatial") as ProjectionMode);
    const savedClip = document.view_state.clip;
    const lowClip = Array.isArray(savedClip) ? Number(savedClip[0]) : NaN;
    const highClip = Array.isArray(savedClip) ? Number(savedClip[1]) : NaN;
    setClip(Number.isFinite(lowClip) && Number.isFinite(highClip) && lowClip >= 0 && highClip <= 100 && lowClip < highClip ? [lowClip, highClip] : [2, 98]);
    const savedOpacity = Number(document.view_state.image_opacity);
    setImageOpacity(Number.isFinite(savedOpacity) ? Math.min(1, Math.max(0, savedOpacity)) : 0.78);
    const savedPointSize = Number(document.view_state.point_size);
    setPointSize(Number.isFinite(savedPointSize) ? Math.min(16, Math.max(2, savedPointSize)) : 6);
    setInspectorOpen(document.view_state.inspector_open !== false);
    setShowImage(document.view_state.show_image !== false);
    setShowSites(document.view_state.show_sites !== false);
    setShowQiRois(document.view_state.show_qi_rois !== false);
    setShowQiOverlay(document.view_state.show_qi_overlay === true);
    setShowQiImages(document.view_state.show_qi_images !== false);
    const savedQiOpacity = Number(document.view_state.qi_image_opacity);
    setQiImageOpacity(Number.isFinite(savedQiOpacity) ? Math.min(1, Math.max(0, savedQiOpacity)) : 0.9);
    setQiImagePalette(["viridis", "cividis", "magma", "gray"].includes(String(document.view_state.qi_image_palette)) ? String(document.view_state.qi_image_palette) : "viridis");
    setQiSharedContrast(document.view_state.qi_shared_contrast !== false);
    setQiLogChoice(typeof document.view_state.qi_log_scale === "object" && document.view_state.qi_log_scale ? document.view_state.qi_log_scale as Record<string, boolean> : {});
    setShowScans(document.view_state.show_scans !== false);
    const savedScanOpacity = Number(document.view_state.scan_opacity);
    setScanOpacity(Number.isFinite(savedScanOpacity) ? Math.min(1, Math.max(0, savedScanOpacity)) : 0.88);
    setScanPalette(["viridis", "cividis", "magma", "gray"].includes(String(document.view_state.scan_palette)) ? String(document.view_state.scan_palette) : "viridis");
    setQiChannel(String(document.view_state.qi_channel ?? opened.qi_channels[0] ?? ""));
    setQiRotations(readQiRotations(document.view_state.qi_rotations));
    setSelectionTimeline([[]]);
    setSelectionIndex(0);
    setSelectedSite(null);
    setSelectedQi(null);
    setQiImage(null);
    setSelectedScan(null);
    setScanImage(null);
    setHoverSite(null);
    setLandmarks([]);
    setMicroscopyAdjustmentId(null);
    setMicroscopyCatalog({ version: "1.0", layers: opened.microscopy_layers ?? [] });
    setMicroscopyVisibility(Object.fromEntries((opened.microscopy_layers ?? []).map((layer) => [layer.id, Boolean(layer.registered && !layer.offline)])));
    setMicroscopyOpacity(Object.fromEntries((opened.microscopy_layers ?? []).map((layer) => [layer.id, 0.85])));
    setMicroscopyChannel(Object.fromEntries((opened.microscopy_layers ?? []).map((layer) => [layer.id, layer.default_channel])));
    setMode("explore");
    remember(recentPath);
  }, [remember]);

  const openProject = useCallback(async (body: { project_yaml?: string; store_path?: string }) => {
    setError(""); setBusy(true); setSnapshotSource(null);
    try { await hydrate(await api.openProject(body)); }
    catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  }, [hydrate]);

  useEffect(() => {
    const storePath = new URLSearchParams(window.location.search).get("store");
    if (storePath && !summary) void openProject({ store_path: storePath });
  }, [openProject, summary]);

  const openSnapshot = useCallback(async (path: string, editable = false, destination?: string) => {
    setError(""); setBusy(true);
    try {
      const opened = await api.openSnapshot({ path, editable, destination });
      setSnapshotSource(editable ? null : path);
      await hydrate(opened, editable ? opened.path : path);
    } catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  }, [hydrate]);

  const refreshAll = useCallback(async () => {
    if (!summary) return;
    try {
      const [nextSummary, nextWorkspace, nextJobs] = await Promise.all([
        api.project(summary.key), api.workspace(summary.key), api.jobs(summary.key),
      ]);
      setSummary(nextSummary); setWorkspace(nextWorkspace); setJobs(nextJobs);
      setMicroscopyCatalog(await api.microscopy(summary.key));
      setRefreshToken((value) => value + 1);
    } catch (cause) { setError(String(cause)); }
  }, [summary]);

  useEffect(() => {
    if (!summary) return;
    let stopped = false;
    api.microscopy(summary.key).then((catalog) => { if (!stopped) setMicroscopyCatalog(catalog); }).catch(() => undefined);
    return () => { stopped = true; };
  }, [refreshToken, summary?.key]);

  useEffect(() => {
    if (!summary) return;
    let stopped = false;
    const poll = async () => {
      try {
        const next = await api.jobs(summary.key);
        if (stopped) return;
        setJobs(next);
        const signature = next.map((job) => `${job.id}:${job.status}`).join("|");
        if (previousJobs.current && signature !== previousJobs.current && next.some((job) => ["done", "failed", "cancelled", "skipped"].includes(job.status))) {
          setWorkspace(await api.workspace(summary.key));
          setSummary(await api.project(summary.key));
          setRefreshToken((value) => value + 1);
        }
        previousJobs.current = signature;
      } catch {
        // A transient poll failure is reported by the next direct action.
      }
    };
    poll();
    const timer = window.setInterval(poll, 1600);
    return () => { stopped = true; window.clearInterval(timer); };
  }, [summary?.key]);

  useEffect(() => {
    if (!summary || !registeredSpatialLayers.length) { setSpatialOverlaySpots({}); return; }
    let cancelled = false;
    Promise.all(registeredSpatialLayers.map(async (layer) => {
      const spots: SpatialSpot[] = [];
      let offset = 0;
      while (!cancelled) {
        const page = await api.spatialTranscriptomicsSpots(summary.key, layer.id, offset, 20000, "stage_um");
        spots.push(...page.spots);
        offset += page.limit;
        if (offset >= page.total_spots) break;
      }
      return { id: layer.id, spots };
    })).then((pages) => {
      if (!cancelled) setSpatialOverlaySpots(Object.fromEntries(pages.map(({ id, spots }) => [id, spots])));
    }).catch((cause) => { if (!cancelled) setError(String(cause)); });
    return () => { cancelled = true; };
  }, [registeredSpatialLayers, summary?.key]);

  useEffect(() => {
    if (!summary) {
      setQiRois(null);
      return;
    }
    let stopped = false;
    api.qiRois(summary.key, coordSystem).then((catalog) => {
      if (stopped) return;
      setQiRois(catalog);
      if (!qiChannel && catalog.default_channel) setQiChannel(catalog.default_channel);
      if (selectedQi && !catalog.rois.some((roi) => roi.id === selectedQi)) setSelectedQi(null);
    }).catch((cause) => {
      if (!stopped) setError(String(cause));
    });
    return () => { stopped = true; };
  }, [coordSystem, refreshToken, summary?.key]);

  useEffect(() => {
    if (!summary?.n_scan_collections) {
      setScanCatalog({ schema_version: "", collections: [], acquisitions: [], channel_specs: [], frequencies_hz: [], warnings: [], coordinate_system: coordSystem });
      return;
    }
    let stopped = false;
    api.scanCollections(summary.key, coordSystem).then((catalog) => {
      if (stopped) return;
      setScanCatalog(catalog);
      setActiveCollectionId((current) => catalog.collections.some((item) => item.id === current) ? current : catalog.collections[0]?.id ?? "");
      setSelectedScan((current) => current && catalog.acquisitions.some((item) => item.id === current) ? current : null);
    }).catch((cause) => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [coordSystem, refreshToken, summary?.key, summary?.n_scan_collections]);

  useEffect(() => {
    if (!summary) {
      setInterpolationCatalog({ schema_version: "", layers: [], coordinate_system: coordSystem });
      return;
    }
    let stopped = false;
    api.interpolations(summary.key, coordSystem).then((catalog) => {
      if (stopped) return;
      setInterpolationCatalog(catalog);
      setSelectedInterpolationId((current) => {
        if (current && catalog.layers.some((item) => item.id === current)) return current;
        return catalog.layers.at(-1)?.id ?? null;
      });
      if (pendingInterpolation.current && catalog.layers.length) {
        pendingInterpolation.current = false;
        setSelectedInterpolationId(catalog.layers.at(-1)?.id ?? null);
        setShowInterpolation(true);
      }
    }).catch((cause) => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [coordSystem, refreshToken, summary?.key]);

  useEffect(() => {
    let objectUrl = "";
    setInterpolationImage(null);
    if (!summary || !showInterpolation || !selectedInterpolationId) return;
    api.interpolationImage(
      summary.key,
      selectedInterpolationId,
      coordSystem,
      clip[0],
      clip[1],
      interpolationPalette,
    ).then((result) => {
      objectUrl = result.url;
      setInterpolationImage(result);
    }).catch((cause) => setError(String(cause)));
    return () => { if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [clip, coordSystem, interpolationPalette, refreshToken, selectedInterpolationId, showInterpolation, summary?.key]);

  useEffect(() => {
    const collection = scanCatalog.collections.find((item) => item.id === activeCollectionId);
    if (!collection) return;
    const available = [...new Set([...collection.channels, ...collection.dynamic_channels,
      ...(summary?.parameter_set?.features.filter(feature => feature.collection_ids.includes(collection.id)).map(feature => feature.id) ?? [])])];
    if (!available.includes(channel)) setChannel(collection.channels[0] ?? collection.dynamic_channels[0] ?? "");
    if (collection.frequencies_hz.length && (scanFrequency === undefined || !collection.frequencies_hz.includes(scanFrequency))) {
      setScanFrequency(collection.frequencies_hz[0]);
    }
    if (!collection.frequencies_hz.length) setScanFrequency(undefined);
    setSelectedScan((current) => current && scanCatalog.acquisitions.some((item) => item.id === current && item.collection_id === collection.id) ? current : null);
    setScanImage(null);
  }, [activeCollectionId, scanCatalog, channel, scanFrequency, summary?.parameter_set?.id]);

  useEffect(() => {
    if (!summary || summary.read_only) return;
    const timer = window.setTimeout(() => {
      api.saveView(summary.key, { channel, scale, coord_system: coordSystem, projection, active_modality_layer_id: activeSpatialLayerId, st_overlay_visibility: spatialOverlayVisibility, inspector_open: inspectorOpen, point_size: pointSize, image_opacity: imageOpacity, clip, show_image: showImage, show_sites: showSites, show_scans: showScans, scan_opacity: scanOpacity, scan_palette: scanPalette, scan_collection_id: activeCollectionId, scan_frequency_hz: scanFrequency, show_qi_rois: showQiRois, show_qi_overlay: showQiOverlay, show_qi_images: showQiImages, qi_image_opacity: qiImageOpacity, qi_image_palette: qiImagePalette, qi_shared_contrast: qiSharedContrast, qi_log_scale: qiLogChoice, qi_channel: qiChannel, qi_rotations: qiRotations, interpolation_layer_id: selectedInterpolationId, show_interpolation: showInterpolation, interpolation_opacity: interpolationOpacity, interpolation_palette: interpolationPalette }).catch(() => undefined);
    }, 700);
    return () => window.clearTimeout(timer);
  }, [activeCollectionId, activeSpatialLayerId, channel, clip, coordSystem, imageOpacity, inspectorOpen, interpolationOpacity, interpolationPalette, pointSize, projection, qiChannel, qiRotations, qiImageOpacity, qiImagePalette, qiLogChoice, qiSharedContrast, scale, scanFrequency, scanOpacity, scanPalette, selectedInterpolationId, showImage, showInterpolation, showQiImages, showQiOverlay, showQiRois, showScans, showSites, spatialOverlayVisibility, summary?.key, summary?.read_only]);

  const qiChannelMeta = qiRois?.channel_meta[qiChannel];
  const qiLogScale = qiLogChoice[qiChannel] ?? (qiChannelMeta?.unit === "Pa");

  // One pooled contrast range per QI channel keeps adjacent maps comparable.
  useEffect(() => {
    setQiRange(null);
    if (!summary || !showQiImages || !qiSharedContrast || !qiChannel || !summary.n_qi_positioned) return;
    let stopped = false;
    api.qiRange(summary.key, qiChannel, 2, 98, qiLogScale).then((range) => { if (!stopped) setQiRange(range); }).catch(() => undefined);
    return () => { stopped = true; };
  }, [qiChannel, qiLogScale, qiSharedContrast, showQiImages, summary?.key, summary?.n_qi_positioned]);

  const qiCanvasImages: QiCanvasImages = {
    visible: showQiImages && Boolean(qiChannel) && (!qiSharedContrast || Boolean(qiRange)),
    channel: qiChannel,
    channelLabel: qiChannelMeta?.label ?? qiChannelMeta?.name ?? readable(qiChannel),
    unit: qiChannelMeta?.unit ?? "",
    opacity: qiImageOpacity,
    palette: qiImagePalette,
    sharedContrast: qiSharedContrast,
    log: qiLogScale,
    range: qiSharedContrast ? qiRange : null,
  };

  useEffect(() => {
    const desktop = window.mechscapeDesktop;
    if (!desktop) return;
    const removeSnapshot = desktop.onOpenSnapshot((path) => openSnapshot(path));
    const removeCrash = desktop.onSidecarCrash(() => setError("The local analysis service stopped. Restart MechScape to recover pending work."));
    return () => { removeSnapshot(); removeCrash(); };
  }, [openSnapshot]);

  const applySelection = useCallback((ids: string[], operation: SelectionMode) => {
    const current = new Set(selectionTimeline[selectionIndex] ?? []);
    const next = operation === "replace" ? new Set(ids) : current;
    if (operation === "add") ids.forEach((id) => next.add(id));
    if (operation === "subtract") ids.forEach((id) => next.delete(id));
    const nextTimeline = [...selectionTimeline.slice(0, selectionIndex + 1), [...next]];
    setSelectionTimeline(nextTimeline.slice(-60));
    setSelectionIndex(Math.min(59, nextTimeline.length - 1));
  }, [selectionIndex, selectionTimeline]);

  const onPick = async (path: string, entry?: FsEntry) => {
    if (browser === "microscopy") {
      setBrowser(null);
      setMicroscopyPath(path);
      return;
    }
    setBrowser(null);
    if (entry?.kind === "snapshot" || path.toLowerCase().endsWith(".mscape")) return openSnapshot(path);
    if (entry?.kind === "zarr_store" || entry?.kind === "sample_project") return openProject({ store_path: path });
    if (entry?.kind === "project_yaml" || entry?.kind === "yaml") return openProject({ project_yaml: path });
    setError(""); setBusy(true);
    try {
      const folder = entry?.kind === "omicslayer_yaml" ? path.slice(0, path.lastIndexOf("/")) : path;
      const opened = await api.openFromFolder(folder);
      await hydrate(opened);
      setMode("process");
    } catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };

  const choosePath = async (kind: "open" | "import" | "snapshot") => {
    if (!window.mechscapeDesktop) {
      setBrowser(kind === "open" ? "store" : kind === "import" ? "project" : "snapshot");
      return;
    }
    const path = await window.mechscapeDesktop.openPath(
      kind === "snapshot" ? "snapshot" : kind === "open" ? "project" : "folder",
    );
    if (!path) return;
    if (kind === "snapshot") await openSnapshot(path);
    else if (kind === "open") {
      const lower = path.toLowerCase();
      await openProject(lower.endsWith(".yaml") || lower.endsWith(".yml")
        ? { project_yaml: path }
        : { store_path: path });
    }
    else await onPick(path);
  };

  const undo = () => setSelectionIndex((index) => Math.max(0, index - 1));
  const redo = () => setSelectionIndex((index) => Math.min(selectionTimeline.length - 1, index + 1));

  const startSnapshot = async (compact: boolean) => {
    if (!summary) return;
    const output = await window.mechscapeDesktop?.saveSnapshot(`${summary.sample_id}${compact ? "-compact" : ""}.mscape`);
    if (!output) return;
    try { const result = await api.createSnapshot(summary.key, output, compact); setJobCenter(true); await api.job(summary.key, result.job_id); }
    catch (cause) { setError(String(cause)); }
    setExportMenu(false);
  };

  const registerJob = (jobId: string) => {
    setJobCenter(true);
    if (!summary) return;
    api.jobs(summary.key).then((next) => {
      setJobs(next);
      previousJobs.current = next.map((job) => `${job.id}:${job.status}`).join("|");
      const registered = next.find((job) => job.id === jobId);
      if (registered && ["done", "failed", "cancelled", "skipped"].includes(registered.status)) {
        void refreshAll();
      }
    }).catch(() => undefined);
  };

  const libraryDialog = sampleLibraryOpen && <SampleLibrary binding={summary?.sample_binding} readOnly={summary?.read_only} onClose={() => setSampleLibraryOpen(false)}
    onOpen={async (sample, source, path) => {const opened = await api.openProject({store_path: path, sample_manifest: sample.manifest_path, acquisition_id: source.id}); await hydrate(opened); setImportWizard(false); setSampleLibraryOpen(false);}}
    onImport={(sample, source) => {setImportPreset({source_folder: source.source_path, base_dir: source.source_path, sample_id: sample.name, sample_manifest: sample.manifest_path, acquisition_id: source.id}); setSampleLibraryOpen(false); setSummary(null); setImportWizard(true);}}
    onAddModality={summary ? (source, path) => {setSampleLibraryOpen(false); if (source.modality === "spatial_transcriptomics") {setSpatialImportPath(path); setSpatialTranscriptomicsDialog("import");} else if (source.modality === "spatial_metabolomics") {setScilsImportPath(path); setScilsDialog("import");} else {setMicroscopyPath(path); setMicroscopyDialog(true);}} : undefined} />;
  if (!summary) {
    if (importWizard) return <><ImportWizard key={importPreset?.acquisition_id ?? "raw"} initialSettings={importPreset} onBrowseSamples={() => setSampleLibraryOpen(true)} onClose={() => setImportWizard(false)} onFinish={async (opened, destinationMode) => { setImportWizard(false); await hydrate(opened); setMode(destinationMode); }} />{libraryDialog}</>;
    return <><HomeScreen busy={busy} error={error} recents={recents} onOpen={() => choosePath("open")} onImport={() => {setImportPreset(undefined); setImportWizard(true);}} onSamples={() => setSampleLibraryOpen(true)} onSnapshot={() => choosePath("snapshot")} onRecent={(path) => path.endsWith(".mscape") ? openSnapshot(path) : openProject({ store_path: path })} onSettings={() => setPluginsOpen(true)} />{libraryDialog}{pluginsOpen && <PluginManagerDialog projectKey={null} readOnly={false} onClose={() => setPluginsOpen(false)} />}{browser && <FileBrowser mode={browser} onPick={onPick} onClose={() => setBrowser(null)} />}</>;
  }

  const activeJobs = jobs.filter((job) => job.status === "queued" || job.status === "running");
  const inspectorHasDetail = (mode === "explore" || mode === "analyze") && !!(selectedSite || selectedScan || selectedQi || selectedSpatialSpot);

  return (
    <div className={`workspace ${inspectorOpen ? "with-inspector" : ""} ${inspectorHasDetail ? "has-inspector-detail" : ""}`}>
      <header className="project-bar">
        <div className="brand-mark" aria-label="MechScape">M</div>
        <button className="project-switcher" onClick={() => setSummary(null)}><span>{summary.sample_id}</span><ChevronDown /></button>
        {summary.read_only ? <span className="read-only-state"><FileArchive /> Read-only snapshot</span> : <span className="save-state"><span className="status-dot" /> All changes saved</span>}
        <div className="project-actions">
          <IconButton label="Browse samples" onClick={() => setSampleLibraryOpen(true)}><Library /></IconButton>
          <IconButton label="Undo selection" disabled={selectionIndex === 0} onClick={undo}><Undo2 /></IconButton>
          <IconButton label="Redo selection" disabled={selectionIndex >= selectionTimeline.length - 1} onClick={redo}><Redo2 /></IconButton>
          <span className="toolbar-divider" />
          <div className="export-anchor"><button className="button secondary" onClick={() => setExportMenu((value) => !value)}><Download /> Export</button>{exportMenu && <ExportMenu summary={summary} onSnapshot={startSnapshot} onClose={() => setExportMenu(false)} />}</div>
          <button className="button job-button" onClick={() => setJobCenter(true)}><Activity className={activeJobs.length ? "spin" : ""} /> Jobs <span>{activeJobs.length}</span></button>
          <IconButton label={inspectorOpen ? "Hide inspector" : "Show inspector"} onClick={() => setInspectorOpen((value) => !value)}>{inspectorOpen ? <PanelRightClose /> : <PanelRightOpen />}</IconButton>
        </div>
      </header>

      <nav className="mode-rail" aria-label="Workspace areas">
        <button className="rail-home" title="Project library" aria-label="Project library" onClick={() => setSummary(null)}><Home /></button>
        <div className="rail-modes">{MODES.map(({ id, label, icon: Icon }) => <button key={id} className={mode === id ? "active" : ""} onClick={() => setMode(id)} title={label} aria-label={label}><Icon /><span>{label}</span></button>)}</div>
        <button title="Settings" aria-label="Settings" onClick={() => setPluginsOpen(true)}><Settings2 /></button>
      </nav>

      <aside className="context-panel">
        {(mode === "explore" || mode === "process") && <ForceCurveQc summary={summary} channel={channel} collectionId={activeCollectionId} groups={workspace.groups} reviews={workspace.qc_reviews ?? []} selection={selection} onSelection={applySelection} onInspect={(id, reference) => {setSelectedSite(id); setQcInspection(reference ? {siteId: id, reference} : null); setSelectedScan(null); setSelectedQi(null); setInspectorOpen(true); setMode("explore");}} onChange={refreshAll} />}
        <ContextPanel
          mode={mode} summary={summary} channel={channel} onChannel={setChannel} scale={scale} onScale={setScale}
          clip={clip} onClip={setClip} imageOpacity={imageOpacity} onImageOpacity={setImageOpacity}
          pointSize={pointSize} onPointSize={setPointSize} showImage={showImage} onShowImage={setShowImage}
          showSites={showSites} onShowSites={setShowSites} qiRois={qiRois} showQiRois={showQiRois} onShowQiRois={setShowQiRois}
          showQiImages={showQiImages} onShowQiImages={setShowQiImages} qiChannel={qiChannel} onQiChannel={setQiChannel} qiImageOpacity={qiImageOpacity} onQiImageOpacity={setQiImageOpacity} qiImagePalette={qiImagePalette} onQiImagePalette={setQiImagePalette} qiSharedContrast={qiSharedContrast} onQiSharedContrast={setQiSharedContrast} qiRange={qiRange}
          qiLogScale={qiLogScale} onQiLogScale={(value) => setQiLogChoice((current) => ({ ...current, [qiChannel]: value }))}
          scanCatalog={scanCatalog} activeCollectionId={activeCollectionId} onActiveCollection={setActiveCollectionId} showScans={showScans} onShowScans={setShowScans} scanOpacity={scanOpacity} onScanOpacity={setScanOpacity} scanPalette={scanPalette} onScanPalette={setScanPalette} selectedScan={selectedScan} onSelectScan={(id) => { setSelectedScan(id); setSelectedQi(null); setSelectedSite(null); setInspectorOpen(true); }} scanFrequency={scanFrequency} onScanFrequency={setScanFrequency}
          selectedQi={selectedQi} onSelectQi={(id) => { setSelectedQi(id); setSelectedSite(null); setInspectorOpen(true); }} groups={workspace.groups} selection={selection}
          onSelectGroup={(group) => applySelection(group.niche_ids, "replace")} onNewGroup={() => setGroupDialog(true)}
          onUpdateGroup={async (id, body) => { await api.updateGroup(summary.key, id, body); await refreshAll(); }}
          projection={projection} onProjection={(value) => { setProjection(value); if (value !== "spatial") setActiveSpatialLayerId(null); }} onRefresh={refreshAll}
          microscopyLayers={microscopyCatalog.layers} microscopyVisibility={microscopyVisibility} onMicroscopyVisibility={(id, visible) => setMicroscopyVisibility((current) => ({ ...current, [id]: visible }))} microscopyOpacity={microscopyOpacity} onMicroscopyOpacity={(id, value) => setMicroscopyOpacity((current) => ({ ...current, [id]: value }))} microscopyChannel={microscopyChannel} onMicroscopyChannel={(id, value) => setMicroscopyChannel((current) => ({ ...current, [id]: value }))} onRegisterMicroscopy={(layer) => setMicroscopyRegistration(layer)} onAddMicroscopy={() => {setMicroscopyPath(""); setMicroscopyDialog(true);}} modalityLayers={workspace.modality_layers ?? []} activeSpatialLayerId={activeSpatialLayerId} onViewSpatialTranscriptomics={(layer) => { setActiveSpatialLayerId(layer.id); setSelectedSpatialSpot(null); setProjection("spatial"); setMode("explore"); }} onAddSpatialTranscriptomics={() => {setSpatialImportPath(""); setSpatialTranscriptomicsDialog("import");}} onAddScils={() => {setScilsImportPath(""); setScilsDialog("import");}} onOpenSpatialTranscriptomics={layer => layer.modality === "spatial_metabolomics" ? setScilsDialog(layer) : setSpatialTranscriptomicsDialog(layer)} onRegisterSpatialTranscriptomics={(layer) => { if (summary.registered) setCoordSystem("registered"); setSpatialRegistrationLayer(layer); }} spatialOverlayVisibility={spatialOverlayVisibility} onSpatialOverlayVisibility={(id, visible) => setSpatialOverlayVisibility((current) => ({ ...current, [id]: visible }))}
          interpolationLayers={interpolationCatalog.layers} selectedInterpolationId={selectedInterpolationId} showInterpolation={showInterpolation} interpolationOpacity={interpolationOpacity} interpolationPalette={interpolationPalette} onInterpolationVisible={(id, visible) => { setSelectedInterpolationId(id); setShowInterpolation(visible); }} onInterpolationOpacity={setInterpolationOpacity} onInterpolationPalette={setInterpolationPalette} onAddInterpolation={() => setInterpolationDialog(true)} onDeleteInterpolation={async (id) => { await api.deleteInterpolation(summary.key, id); if (selectedInterpolationId === id) { setSelectedInterpolationId(null); setShowInterpolation(false); setInterpolationImage(null); } await refreshAll(); }}
        />
      </aside>

      <main className="view-panel">
        {(mode === "explore" || mode === "process") && (
          <div className={`linked-view-grid ${projection === "split" && mode === "explore" ? "split" : ""}`}>
            {(projection !== "pca" || mode === "process") && (mode === "explore" && activeSpatialLayer
              ? <SpatialTranscriptomicsCanvas key={`${summary.key}:${activeSpatialLayer.id}`} projectKey={summary.key} layer={activeSpatialLayer} readOnly={summary.read_only} selectedSpot={selectedSpatialSpot} onSelectSpot={setSelectedSpatialSpot} onBack={() => { setActiveSpatialLayerId(null); setSelectedSpatialSpot(null); }} onDetails={() => activeSpatialLayer.modality === "spatial_metabolomics" ? setScilsDialog(activeSpatialLayer) : setSpatialTranscriptomicsDialog(activeSpatialLayer)} />
              : <Canvas projectKey={summary.key} coordSystem={coordSystem} onCoordSystem={setCoordSystem} landmarks={landmarks} onLandmarks={setLandmarks} registered={summary.registered} readOnly={summary.read_only} onRegistered={refreshAll} refreshToken={refreshToken} channel={channel} onChannel={setChannel} selection={selection} onSelection={applySelection} selectedSite={selectedSite ?? hoverSite} onSelectedSite={(id) => { setSelectedSite(id); if (id) { setSelectedOverlayLayerId(null); setSelectedQi(null); setSelectedScan(null); } }} onHoverSite={setHoverSite} tool={selectionTool} onTool={setSelectionTool} scale={scale} clip={clip} imageOpacity={imageOpacity} pointSize={pointSize} showImage={showImage} showSites={showSites} qiRois={qiRois} showQiRois={showQiRois} selectedQi={selectedQi} onSelectedQi={(id) => { setSelectedQi(id); if (id) { setSelectedOverlayLayerId(null); setSelectedSite(null); setSelectedScan(null); setInspectorOpen(true); } }} qiOverlay={qiImage} showQiOverlay={showQiOverlay} qiImages={qiCanvasImages} scanCatalog={scanCatalog} activeCollectionId={activeCollectionId} scanFrequency={scanFrequency} showScans={showScans} scanOpacity={scanOpacity} scanPalette={scanPalette} selectedScan={selectedScan} onSelectedScan={(id) => { setSelectedScan(id); if (id) { setSelectedOverlayLayerId(null); setSelectedSite(null); setSelectedQi(null); setInspectorOpen(true); } }} scanOverlay={scanImage} interpolationOverlay={interpolationImage} interpolationOpacity={interpolationOpacity} onSites={setSites} microscopyLayers={microscopyCatalog.layers} microscopyVisibility={microscopyVisibility} microscopyOpacity={microscopyOpacity} microscopyChannel={microscopyChannel} microscopyAdjustmentId={microscopyAdjustmentId} onMicroscopyAdjustment={setMicroscopyAdjustmentId} onMicroscopyAdjusted={refreshAll} onSitePositionsSaved={refreshAll} spatialSpotOverlays={activeSpatialOverlays} onSelectedSpatialSpot={(layer, spot) => { setSelectedOverlayLayerId(layer.id); setSelectedSpatialSpot({...spot}); setSelectedSite(null); setSelectedQi(null); setSelectedScan(null); setInspectorOpen(true); }} />)}
            {mode === "explore" && projection !== "spatial" && <ProjectionPanel run={latestPca} selection={selection} onSelection={applySelection} activeSite={selectedSite ?? hoverSite} onSelectedSite={setSelectedSite} onHoverSite={setHoverSite} onConfigure={() => setMode("analyze")} />}
          </div>
        )}
        {mode === "analyze" && <AnalysisWorkspace summary={summary} initialChannel={channel} initialCollectionId={activeCollectionId} groups={workspace.groups} analyses={workspace.analyses} selection={selection} onSelection={applySelection} activeSite={selectedSite ?? hoverSite} onSelectedSite={setSelectedSite} onHoverSite={setHoverSite} onJob={registerJob} />}
        {mode === "cohort" && <CohortWorkspace summary={summary} cohorts={workspace.cohorts} onRefresh={refreshAll} />}
        {mode === "history" && <HistoryWorkspace summary={summary} fits={workspace.fits} analyses={workspace.analyses} jobs={jobs} />}
{(mode === "explore" || mode === "process" || mode === "analyze") && !(mode === "explore" && activeSpatialLayer) && <ResultsDrawer summary={summary} sites={sites} collectionId={activeCollectionId} frequencyHz={scanFrequency} selection={selection} channel={channel} groups={workspace.groups} analyses={workspace.analyses} onAnalyze={() => setMode("analyze")} onSelect={ids => applySelection(ids, "replace")} onInspect={id => { setSelectedSite(id); setSelectedScan(null); setSelectedQi(null); setInspectorOpen(true); }} />}
      </main>

      {inspectorOpen && inspectorHasDetail && <div className="compact-inspector-close"><IconButton label="Close niche inspector" onClick={() => setInspectorOpen(false)}><X /></IconButton></div>}

      {inspectorOpen && <aside className="inspector-panel">{mode === "explore" && activeSpatialLayer ? <SpatialSpotInspector layer={activeSpatialLayer} spot={selectedSpatialSpot} /> : mode === "explore" && selectedOverlayLayer ? <SpatialSpotInspector layer={selectedOverlayLayer} spot={selectedSpatialSpot} frame="stage_um" /> : selectedScan ? <ScanInspector summary={summary} catalog={scanCatalog} scanId={selectedScan} quantity={channel} frequencyHz={scanCatalog.collections.length ? scanFrequency : undefined} coordSystem={coordSystem} onQuantity={setChannel} onFrequency={setScanFrequency} onSelectScan={setSelectedScan} onImage={setScanImage} refreshToken={refreshToken} /> : selectedQi ? <QiInspector summary={summary} catalog={qiRois} roiId={selectedQi} channel={qiChannel} onChannel={setQiChannel} coordSystem={coordSystem} showOverlay={showQiOverlay} onShowOverlay={setShowQiOverlay} rotation={qiRotations[selectedQi] ?? DEFAULT_QI_ROTATION} onRotation={(angle) => setQiRotations((current) => updateQiRotation(current, selectedQi, angle))} onSelectRoi={(id) => { setSelectedQi(id); setSelectedSite(null); setSelectedScan(null); }} onImage={setQiImage} /> : <NicheInspector summary={summary} featureId={channel} qcReference={qcInspection?.siteId === selectedSite ? qcInspection.reference : undefined} siteId={selectedSite ?? hoverSite} frequencyHz={scanCatalog.collections.length ? scanFrequency : undefined} refreshToken={refreshToken} onJob={registerJob} onSelectSite={(id) => { setSelectedSite(id); setSelectedQi(null); setSelectedScan(null); applySelection([id], "replace"); }} />}</aside>}

      {summary.read_only && snapshotSource && <div className="snapshot-banner"><FileArchive /><span><strong>Portable snapshot</strong> Processing and annotations are locked.</span><button className="button primary compact" onClick={async () => { const destination = await window.mechscapeDesktop?.chooseEditableCopy(); if (destination) await openSnapshot(snapshotSource, true, destination); }}>Create editable copy</button></div>}
      {recoveryPath && <RecoveryDialog path={recoveryPath} onClose={() => setRecoveryPath(null)} onRecovered={async () => { const path = recoveryPath; setRecoveryPath(null); setError(""); await openProject({store_path: path}); }} />}
      {error && <div className="toast error-toast" role="alert"><span>{error}</span><button onClick={() => setError("")} aria-label="Dismiss"><X /></button></div>}
      {pluginsOpen && <PluginManagerDialog projectKey={summary.key} readOnly={summary.read_only} onClose={() => setPluginsOpen(false)} />}
      {libraryDialog}
      {scilsDialog && <ScilsDialog projectKey={summary.key} initialPath={scilsImportPath} layer={scilsDialog === "import" ? null : scilsDialog} readOnly={summary.read_only} onClose={() => setScilsDialog(null)} onImported={async layerId => {await refreshAll(); const document = await api.workspace(summary.key); setWorkspace(document); const imported = document.modality_layers?.find(layer => layer.id === layerId); setSelectedSpatialSpot(null); setProjection("spatial"); setMode("explore"); if (imported && summary.n_sites > 0) {setActiveSpatialLayerId(null); setSpatialRegistrationLayer(imported);} else setActiveSpatialLayerId(imported?.id ?? null);}} />}
      {spatialTranscriptomicsDialog && <SpatialTranscriptomicsDialog projectKey={summary.key} initialPath={spatialImportPath} layer={spatialTranscriptomicsDialog === "import" ? null : spatialTranscriptomicsDialog} readOnly={summary.read_only} onClose={() => setSpatialTranscriptomicsDialog(null)} onImported={async () => { await refreshAll(); const document = await api.workspace(summary.key); setWorkspace(document); const imported = (document.modality_layers ?? []).filter((layer) => layer.modality === "spatial_transcriptomics").at(-1); setSelectedSpatialSpot(null); setProjection("spatial"); setMode("explore"); if (imported && summary.n_sites > 0) { setActiveSpatialLayerId(null); if (summary.registered) setCoordSystem("registered"); setSpatialRegistrationLayer(imported); } else setActiveSpatialLayerId(imported?.id ?? null); }} />}
      {spatialRegistrationLayer && <SpatialTranscriptomicsRegistrationDialog projectKey={summary.key} layer={spatialRegistrationLayer} imageCoordinateSystem={summary.registered ? "registered" : "stage_um"} onClose={() => setSpatialRegistrationLayer(null)} onDone={async (layer) => { await refreshAll(); setWorkspace(await api.workspace(summary.key)); setActiveSpatialLayerId(null); setSelectedSpatialSpot(null); setSelectedOverlayLayerId(null); setSpatialOverlayVisibility((current) => ({ ...current, [layer.id]: true })); }} />}
      {browser && <FileBrowser mode={browser} onPick={onPick} onClose={() => setBrowser(null)} />}
      {microscopyDialog && <MicroscopyImportDialog projectKey={summary.key} initialPath={microscopyPath} onBrowse={() => setBrowser("microscopy")} onClose={() => setMicroscopyDialog(false)} onJob={registerJob} />}
      {interpolationDialog && <SpatialInterpolationDialog summary={summary} catalog={scanCatalog} activeCollectionId={activeCollectionId} activeQuantity={channel} activeFrequency={scanFrequency} onClose={() => setInterpolationDialog(false)} onJob={(jobId) => { pendingInterpolation.current = true; registerJob(jobId); }} />}
      {microscopyRegistration && <MicroscopyRegistrationDialog projectKey={summary.key} layer={microscopyRegistration} sites={sites} onClose={() => setMicroscopyRegistration(null)} onDone={refreshAll} />}
      {groupDialog && <GroupDialog count={selection.size} readOnly={summary.read_only} onClose={() => setGroupDialog(false)} onSave={async (name, color, note) => { await api.createGroup(summary.key, { name, color, note, niche_ids: [...selection] }); setGroupDialog(false); await refreshAll(); }} />}
      {jobCenter && <JobCenter projectKey={summary.key} jobs={jobs} onClose={() => setJobCenter(false)} onChange={refreshAll} />}
    </div>
  );
}

function ContextPanel(props: {
  mode: WorkspaceMode; summary: ProjectSummary; channel: string; onChannel: (value: string) => void;
  scale: "linear" | "log"; onScale: (value: "linear" | "log") => void; clip: [number, number]; onClip: (value: [number, number]) => void;
  imageOpacity: number; onImageOpacity: (value: number) => void; pointSize: number; onPointSize: (value: number) => void;
  showImage: boolean; onShowImage: (value: boolean) => void; showSites: boolean; onShowSites: (value: boolean) => void;
  qiRois: QiRoiCollection | null; showQiRois: boolean; onShowQiRois: (value: boolean) => void;
  showQiImages: boolean; onShowQiImages: (value: boolean) => void; qiChannel: string; onQiChannel: (value: string) => void;
  qiImageOpacity: number; onQiImageOpacity: (value: number) => void; qiImagePalette: string; onQiImagePalette: (value: string) => void;
  qiSharedContrast: boolean; onQiSharedContrast: (value: boolean) => void; qiRange: QiChannelRange | null;
  qiLogScale: boolean; onQiLogScale: (value: boolean) => void;
  selectedQi: string | null; onSelectQi: (roiId: string) => void;
  scanCatalog: ScanCatalog; activeCollectionId: string; onActiveCollection: (id: string) => void;
  showScans: boolean; onShowScans: (value: boolean) => void; selectedScan: string | null; onSelectScan: (id: string) => void;
  scanOpacity: number; onScanOpacity: (value: number) => void; scanPalette: string; onScanPalette: (value: string) => void;
  scanFrequency?: number; onScanFrequency: (value: number | undefined) => void;
  microscopyLayers: MicroscopyLayer[]; microscopyVisibility: Record<string, boolean>; onMicroscopyVisibility: (id: string, visible: boolean) => void; microscopyOpacity: Record<string, number>; onMicroscopyOpacity: (id: string, value: number) => void; microscopyChannel: Record<string, string>; onMicroscopyChannel: (id: string, value: string) => void; onRegisterMicroscopy: (layer: MicroscopyLayer) => void; onAddMicroscopy: () => void;
  modalityLayers: ModalityLayer[]; activeSpatialLayerId: string | null; onViewSpatialTranscriptomics: (layer: ModalityLayer) => void; onAddSpatialTranscriptomics: () => void; onAddScils: () => void; onOpenSpatialTranscriptomics: (layer: ModalityLayer) => void; onRegisterSpatialTranscriptomics: (layer: ModalityLayer) => void; spatialOverlayVisibility: Record<string, boolean>; onSpatialOverlayVisibility: (id: string, visible: boolean) => void;
  interpolationLayers: InterpolationLayer[]; selectedInterpolationId: string | null; showInterpolation: boolean; interpolationOpacity: number; interpolationPalette: string; onInterpolationVisible: (id: string, visible: boolean) => void; onInterpolationOpacity: (value: number) => void; onInterpolationPalette: (value: string) => void; onAddInterpolation: () => void; onDeleteInterpolation: (id: string) => Promise<void>;
  groups: SelectionGroup[]; selection: Set<string>; onSelectGroup: (group: SelectionGroup) => void; onNewGroup: () => void;
  onUpdateGroup: (id: string, body: Partial<SelectionGroup>) => void; projection: ProjectionMode; onProjection: (value: ProjectionMode) => void; onRefresh: () => void;
}) {
  const [query, setQuery] = useState("");
  if (props.mode === "process") return <PipelinePanel summary={props.summary} onChange={props.onRefresh} />;
  if (props.mode !== "explore") return <ModeSummary mode={props.mode} summary={props.summary} />;
  const filtered = props.summary.channels.filter((channel) => channel.toLowerCase().includes(query.toLowerCase()));
  const activeCollection = props.scanCatalog.collections.find((item) => item.id === props.activeCollectionId);
  const collectionScans = props.scanCatalog.acquisitions.filter((item) => item.collection_id === props.activeCollectionId);
  const scanChannels = activeCollection ? [...new Set([...activeCollection.channels, ...activeCollection.dynamic_channels])] : [];
  const filteredChannels = (activeCollection ? scanChannels : filtered).filter((name) => !name.startsWith("mechanomics.") && name.toLowerCase().includes(query.toLowerCase()));
  const qiGroups = ["Core", "Margin", "Unlabelled", "Unplaced"].map((label) => ({
    label,
    rois: props.qiRois?.rois.filter((roi) => roi.label === label) ?? [],
  })).filter((group) => group.rois.length > 0);
  const spatialLayerGroups = ["spatial_transcriptomics", "spatial_metabolomics"].map(kind => ({kind, label: kind === "spatial_metabolomics" ? "Spatial metabolomics" : "Spatial transcriptomics", layers: props.modalityLayers.filter(layer => layer.modality === kind)}));
  const mechanomicsLayerCount = 1 + Number(props.summary.n_qi_rois > 0) + Number(props.summary.n_qi_positioned > 0) + props.interpolationLayers.length;
  return <>
    <div className="panel-heading block-heading"><div><span className="eyebrow">Explore</span><h2>Layers & features</h2></div></div>
    <div className="projection-segment">{(["spatial", "pca", "split"] as ProjectionMode[]).map((value) => <button key={value} className={props.projection === value ? "active" : ""} onClick={() => props.onProjection(value)}>{value === "pca" ? "PCA" : readable(value)}</button>)}</div>
    <label className="search-field"><Search /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search channels" aria-label="Search channels" /></label>
    <section className="panel-section">
      <div className="section-title"><h3>Layers</h3><div className="layer-add-actions"><button className="icon-button" title="Add microscopy image" aria-label="Add microscopy image" onClick={props.onAddMicroscopy}><Plus /></button><button className="icon-button" title="Import spatial transcriptomics" aria-label="Import spatial transcriptomics" disabled={props.summary.read_only} onClick={props.onAddSpatialTranscriptomics}><Database /></button><button className="icon-button" title="Import SCiLS metabolomics" aria-label="Import SCiLS metabolomics" disabled={props.summary.read_only} onClick={props.onAddScils}><FlaskConical /></button><button className="icon-button" title="Spatial interpolation" aria-label="Spatial interpolation" disabled={!props.scanCatalog.collections.length || props.summary.read_only} onClick={props.onAddInterpolation}><Sparkles /></button></div></div>
      <details className="layer-class" open><summary><ChevronDown /><strong>Mechanomics</strong><span>{mechanomicsLayerCount}</span></summary><div className="layer-class-children">
        {props.summary.n_scan_collections > 0 ? <label className="layer-row"><input type="checkbox" checked={props.showScans} onChange={(event) => props.onShowScans(event.target.checked)} /><span className="layer-swatch site-swatch" />AFM scans</label> : <label className="layer-row"><input type="checkbox" checked={props.showSites} onChange={(event) => props.onShowSites(event.target.checked)} /><span className="layer-swatch site-swatch" />Measurement niches</label>}
        {props.summary.n_qi_rois > 0 && <label className="layer-row"><input type="checkbox" checked={props.showQiRois} onChange={(event) => props.onShowQiRois(event.target.checked)} /><span className="layer-swatch qi-swatch" />High-resolution QI footprints</label>}
        {props.summary.n_qi_positioned > 0 && <QiImageLayerControls {...props} />}
        {props.interpolationLayers.map((layer) => <InterpolationLayerRow key={layer.id} layer={layer} visible={props.showInterpolation && props.selectedInterpolationId === layer.id} opacity={props.interpolationOpacity} palette={props.interpolationPalette} onVisible={(visible) => props.onInterpolationVisible(layer.id, visible)} onOpacity={props.onInterpolationOpacity} onPalette={props.onInterpolationPalette} onDelete={async () => { if (window.confirm(`Remove ${layer.name}?`)) await props.onDeleteInterpolation(layer.id); }} />)}
        <button className="derived-layer-action" disabled={!props.scanCatalog.collections.length || props.summary.read_only} onClick={props.onAddInterpolation}><Sparkles /> Create spatial interpolation</button>
        {activeCollection?.method === "qi" ? <><ControlSlider label="QI overlay opacity" value={props.scanOpacity} min={0} max={1} step={0.05} onChange={props.onScanOpacity} /><label className="mini-slider"><span>QI palette</span><select value={props.scanPalette} onChange={(event) => props.onScanPalette(event.target.value)}><option value="viridis">Viridis</option><option value="cividis">Cividis</option><option value="magma">Magma</option><option value="gray">Gray</option></select></label></> : <ControlSlider label="Point size" value={props.pointSize} min={2} max={16} step={1} onChange={props.onPointSize} />}
      </div></details>
      <details className="layer-class" open><summary><ChevronDown /><strong>Microscopy</strong><span>{1 + props.microscopyLayers.length}</span></summary><div className="layer-class-children">
        <label className="layer-row"><input type="checkbox" checked={props.showImage} onChange={(event) => props.onShowImage(event.target.checked)} /><span className="layer-swatch tissue-swatch" />Tissue image</label>
        <ControlSlider label="Tissue opacity" value={props.imageOpacity} min={0} max={1} step={0.05} onChange={props.onImageOpacity} />
        {props.microscopyLayers.map((layer) => <MicroscopyLayerRow key={layer.id} layer={layer} visible={props.microscopyVisibility[layer.id] ?? false} opacity={props.microscopyOpacity[layer.id] ?? 0.85} channel={props.microscopyChannel[layer.id] ?? layer.default_channel} onChannel={(value) => props.onMicroscopyChannel(layer.id, value)} onVisible={(value) => props.onMicroscopyVisibility(layer.id, value)} onOpacity={(value) => props.onMicroscopyOpacity(layer.id, value)} onRegister={() => props.onRegisterMicroscopy(layer)} onDelete={async () => { if (window.confirm(`Remove ${layer.name}?`)) await api.deleteMicroscopy(props.summary.key, layer.id); props.onRefresh(); }} onFeatures={async () => { await api.microscopyFeatures(props.summary.key, layer.id, layer.channels.filter((name) => name !== "Gray")); props.onRefresh(); }} />)}
      </div></details>
      {spatialLayerGroups.filter(group => group.layers.length).map(group => <details className="layer-class" open key={group.kind}><summary><ChevronDown /><strong>{group.label}</strong><span>{group.layers.length}</span></summary><div className="layer-class-children">
        {group.layers.map((layer) => <div className={`st-layer-entry ${props.activeSpatialLayerId === layer.id ? "active" : ""}`} key={layer.id}>
          <div className="st-layer-entry-main"><button className="st-layer-row" title="View source spots" onClick={() => props.onViewSpatialTranscriptomics(layer)}><Database /><span><strong>{layer.name}</strong><small>{Number(layer.metadata.n_spots ?? 0).toLocaleString()} spots · {layer.active_transform_id ? "registered to niches" : spatialSourceUnit(layer)}</small></span></button><button className="icon-button st-layer-inspect" title={layer.modality === "spatial_metabolomics" ? "Inspect m/z intensities" : "Inspect genes and reference image"} aria-label={`Inspect ${layer.name}`} onClick={() => props.onOpenSpatialTranscriptomics(layer)}><Search /></button></div>
          <div className="st-layer-actions"><button className="button quiet compact" disabled={props.summary.read_only} onClick={() => props.onRegisterSpatialTranscriptomics(layer)}><LocateFixed /> {layer.active_transform_id ? "Registration versions" : "Register to niches"}</button>{layer.active_transform_id && <label title="Show registered spots over mechanomics niches"><input type="checkbox" checked={props.spatialOverlayVisibility[layer.id] !== false} onChange={(event) => props.onSpatialOverlayVisibility(layer.id, event.target.checked)} /> Overlay</label>}</div>
        </div>)}
      </div></details>)}
    </section>
    {props.scanCatalog.collections.length > 0 && <section className="panel-section scan-browser"><div className="section-title"><h3>AFM scans</h3><span>{props.summary.n_scan_acquisitions}</span></div><div className="scan-collection-list">{props.scanCatalog.collections.map((collection) => <button key={collection.id} className={collection.id === props.activeCollectionId ? "selected" : ""} onClick={() => props.onActiveCollection(collection.id)}><span><strong>{collection.label}</strong><small>{collection.n_acquisitions} scans · {collection.n_pixels.toLocaleString()} pixels</small></span>{collection.warnings.length > 0 && <TriangleAlert />}</button>)}</div>{activeCollection && <><div className="scan-collection-detail"><span>{activeCollection.grid_x}×{activeCollection.grid_y}</span><span>{formatSampling(activeCollection.sampling_x_um, activeCollection.sampling_y_um)} measured</span><span>{activeCollection.n_processed}/{activeCollection.n_acquisitions} processed</span></div>{activeCollection.frequencies_hz.length > 0 && <label className="mini-slider"><span>Frequency</span><select value={props.scanFrequency ?? activeCollection.frequencies_hz[0]} onChange={(event) => props.onScanFrequency(Number(event.target.value))}>{activeCollection.frequencies_hz.map((value) => <option value={value} key={value}>{value} Hz</option>)}</select></label>}<div className="scan-acquisition-list">{collectionScans.map((scan) => <button key={scan.id} className={props.selectedScan === scan.id ? "selected" : ""} onClick={() => props.onSelectScan(scan.id)}><span>{scan.timestamp.replace("T", " ")}</span><small>{scan.grid.x}×{scan.grid.y}{scan.processed ? " · Processed" : " · Incomplete"}</small></button>)}</div></>}</section>}
    <MechanicalFeatureBrowser summary={props.summary} collectionId={props.activeCollectionId} query={query} channel={props.channel} onChannel={props.onChannel} onRefresh={props.onRefresh} />
    <section className="panel-section"><details open={!props.summary.parameter_set}><summary>{props.summary.parameter_set ? "Legacy channels" : "Mechanical channels"} · {filteredChannels.length}</summary><div className="channel-list">{filteredChannels.map((name) => <button key={name} className={props.channel === name ? "selected" : ""} onClick={() => props.onChannel(name)}><span className="channel-dot" /><span>{readable(name)}</span><small>{props.summary.channel_meta[name]?.unit}</small></button>)}</div></details><div className="scale-segment"><button className={props.scale === "linear" ? "active" : ""} onClick={() => props.onScale("linear")}>Linear</button><button className={props.scale === "log" ? "active" : ""} onClick={() => props.onScale("log")}>Log</button></div><div className="clip-controls"><label>Low P<input type="number" min="0" max={props.clip[1] - 1} value={props.clip[0]} onChange={(event) => props.onClip([Number(event.target.value), props.clip[1]])} /></label><label>High P<input type="number" min={props.clip[0] + 1} max="100" value={props.clip[1]} onChange={(event) => props.onClip([props.clip[0], Number(event.target.value)])} /></label></div></section>
    {qiGroups.length > 0 && <section className="panel-section qi-browser"><div className="section-title"><h3>High-resolution QI</h3><span>{props.qiRois?.rois.length ?? 0}</span></div>{qiGroups.map((group) => <div className="qi-group" key={group.label}><div className="qi-group-title"><span className={`qi-group-dot ${group.label.toLowerCase()}`} /><strong>{group.label}</strong><small>{group.rois.length}</small></div><div className="qi-roi-list">{group.rois.map((roi) => <button key={roi.id} className={props.selectedQi === roi.id ? "selected" : ""} onClick={() => props.onSelectQi(roi.id)}><span>{roi.timestamp.replace("T", " ")}</span><small>{roi.processed ? `${roi.channels.length} channels` : "Topography only"}</small></button>)}</div></div>)}</section>}
    <section className="panel-section groups-section"><div className="section-title"><h3>Groups</h3><button className="icon-button" title="Save selection as group" aria-label="Save selection as group" disabled={!props.selection.size || props.summary.read_only} onClick={props.onNewGroup}><Plus /></button></div>{props.groups.length ? props.groups.map((group) => <div className={`group-row ${group.excluded ? "excluded" : ""}`} key={group.id}><button onClick={() => props.onSelectGroup(group)}><span className="group-swatch" style={{ background: group.color }} /><span><strong>{group.name}</strong><small>{group.niche_ids.length} niches</small></span></button><label title="Exclude from analyses"><input type="checkbox" checked={group.excluded} disabled={props.summary.read_only} onChange={(event) => props.onUpdateGroup(group.id, { excluded: event.target.checked, exclusion_reason: event.target.checked ? "Excluded in workspace" : "" })} /><span>Exclude</span></label></div>) : <div className="form-empty">Save a selection to create a reusable analysis group.</div>}</section>
  </>;
}

function ProjectionPanel({ run, selection, onSelection, activeSite, onSelectedSite, onHoverSite, onConfigure }: { run?: AnalysisRun; selection: Set<string>; onSelection: (ids: string[], mode: SelectionMode) => void; activeSite: string | null; onSelectedSite: (id: string | null) => void; onHoverSite: (id: string | null) => void; onConfigure: () => void }) {
  return <section className="projection-panel"><header><div><span className="eyebrow">Linked projection</span><h2>PCA</h2></div>{run && <span>{((run.result.explained_variance_ratio ?? []) as number[]).slice(0, 2).map((value) => `${(value * 100).toFixed(1)}%`).join(" / ")}</span>}</header>{run ? <PcaProjection run={run} selection={selection} onSelection={onSelection} activeSite={activeSite} onSelectedSite={onSelectedSite} onHoverSite={onHoverSite} compact /> : <div className="analysis-empty"><BarChart3 /><strong>PCA has not been calculated</strong><button className="button primary compact" onClick={onConfigure}>Configure PCA</button></div>}</section>;
}

function InterpolationLayerRow({ layer, visible, opacity, palette, onVisible, onOpacity, onPalette, onDelete }: { layer: InterpolationLayer; visible: boolean; opacity: number; palette: string; onVisible: (value: boolean) => void; onOpacity: (value: number) => void; onPalette: (value: string) => void; onDelete: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const frequency = layer.frequency_hz === null ? "" : ` · ${layer.frequency_hz.toLocaleString()} Hz`;
  return <div className="interpolation-layer-row">
    <label className="layer-row" title={layer.available === false ? "This layer is unavailable in the selected coordinate system" : "Show this derived interpolation surface"}><input type="checkbox" checked={visible && layer.available !== false} disabled={layer.available === false} onChange={(event) => onVisible(event.target.checked)} /><span className="layer-swatch interpolation-swatch" /><span className="layer-label"><strong>{layer.name}</strong><small>{readable(layer.method)} · {formatSampling(layer.pixel_size_um, layer.pixel_size_um)}{frequency}</small></span></label>
    {visible && <><label className="mini-slider"><span>Opacity</span><input type="range" min="0" max="1" step="0.05" value={opacity} onChange={(event) => onOpacity(Number(event.target.value))} /></label><label className="mini-slider"><span>Palette</span><select value={palette} onChange={(event) => onPalette(event.target.value)}><option value="viridis">Viridis</option><option value="cividis">Cividis</option><option value="magma">Magma</option><option value="gray">Gray</option></select></label></>}
    <div className="microscopy-row-actions"><button className="button quiet compact" disabled={busy} onClick={async () => { setBusy(true); try { await onDelete(); } finally { setBusy(false); } }}>{busy ? "Removing…" : "Remove"}</button></div>
  </div>;
}

function MicroscopyLayerRow({ layer, visible, opacity, channel, onChannel, onVisible, onOpacity, onRegister, onDelete, onFeatures }: { layer: MicroscopyLayer; visible: boolean; opacity: number; channel: string; onChannel: (value: string) => void; onVisible: (value: boolean) => void; onOpacity: (value: number) => void; onRegister: () => void; onDelete: () => void; onFeatures: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const status = layer.offline ? "Offline" : layer.source_changed ? "Changed" : layer.registration?.stale ? "Registration stale" : layer.registered ? "Registered" : "Unregistered";
  const displayable = layer.registered && !layer.offline && !layer.source_changed && !layer.registration?.stale;
  const displayChannels = layer.default_channel === "composite" || layer.is_rgb ? ["composite", ...layer.channels] : layer.channels;
  return <div className="microscopy-layer-row">
    <label className="layer-row" title={displayable ? "Show this registered layer on the spatial map" : "Preview and register this image before displaying it on the spatial map"}><input type="checkbox" checked={displayable && visible} disabled={!displayable} onChange={(event) => onVisible(event.target.checked)} /><span className="layer-swatch microscopy-swatch" /><span className="layer-label"><strong>{layer.name}</strong><small>{layer.format.toUpperCase()} · {status}</small></span></label>
    {!layer.registered && !layer.offline && <p className="microscopy-layer-hint">Preview is available. Register the slide to overlay it with the tissue and niches.</p>}
    {displayable && visible && <label className="mini-slider"><span>Opacity</span><input type="range" min="0" max="1" step="0.05" value={opacity} onChange={(event) => onOpacity(Number(event.target.value))} /></label>}
    {displayable && visible && displayChannels.length > 1 && <label className="mini-slider"><span>Channel</span><select value={channel} onChange={(event) => onChannel(event.target.value)}>{displayChannels.map((name) => <option key={name} value={name}>{name === "composite" ? "Composite (RGB)" : name}</option>)}</select></label>}
    <div className="microscopy-row-actions"><button className="button quiet compact" disabled={busy || layer.offline} onClick={onRegister}>{layer.registered ? "Preview / re-register" : "Preview / register"}</button><button className="button quiet compact" disabled={busy || layer.offline || !layer.registered} onClick={async () => { setBusy(true); try { await onFeatures(); } finally { setBusy(false); } }}>{busy ? "Measuring…" : layer.features_stale ? "Recompute" : "Measure niches"}</button><button className="button quiet compact" onClick={onDelete}>Remove</button></div>
  </div>;
}

function ModeSummary({ mode, summary }: { mode: WorkspaceMode; summary: ProjectSummary }) {
  const detail = mode === "analyze" ? ["Guided analyses", `${summary.analysis_count} saved runs`] : mode === "cohort" ? ["Cohort", `${summary.cohort_count} manifests`] : ["History", `${summary.fit_count + summary.analysis_count} scientific versions`];
  return <><div className="panel-heading block-heading"><div><span className="eyebrow">{mode}</span><h2>{detail[0]}</h2></div></div><section className="panel-section"><p className="panel-copy">{detail[1]}</p><dl className="context-facts"><div><dt>Sample</dt><dd>{summary.sample_id}</dd></div><div><dt>Niches</dt><dd>{summary.n_sites.toLocaleString()}</dd></div><div><dt>Channels</dt><dd>{summary.channels.length}</dd></div></dl></section></>;
}

function GroupDialog({ count, readOnly, onClose, onSave }: { count: number; readOnly: boolean; onClose: () => void; onSave: (name: string, color: string, note: string) => void }) {
  const [name, setName] = useState(`Selection ${new Date().toLocaleDateString()}`); const [color, setColor] = useState("#2d8f7b"); const [note, setNote] = useState("");
  const colors = ["#2d8f7b", "#4477aa", "#cc6677", "#aa3377", "#228833", "#ee7733", "#999933"];
  return <div className="modal-backdrop"><section className="group-dialog" role="dialog" aria-modal="true" aria-labelledby="group-title"><header><div><span className="eyebrow">{count} niches</span><h2 id="group-title">Save selection</h2></div><IconButton label="Close" onClick={onClose}><X /></IconButton></header><label>Name<input autoFocus value={name} onChange={(event) => setName(event.target.value)} /></label><fieldset><legend>Color</legend><div className="color-swatches">{colors.map((value) => <button key={value} className={color === value ? "active" : ""} style={{ background: value }} onClick={() => setColor(value)} aria-label={`Use color ${value}`} />)}</div></fieldset><label>Notes<textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} /></label><footer><button className="button quiet" onClick={onClose}>Cancel</button><button className="button primary" disabled={!name.trim() || readOnly} onClick={() => onSave(name, color, note)}>Save group</button></footer></section></div>;
}

function ExportMenu({ summary, onSnapshot, onClose }: { summary: ProjectSummary; onSnapshot: (compact: boolean) => void; onClose: () => void }) {
  return <div className="export-menu"><a href={api.tableExportUrl(summary.key, "csv")} download onClick={onClose}><Download /><span><strong>Observation table</strong><small>CSV with coordinates and channels</small></span></a><a href={api.tableExportUrl(summary.key, "parquet")} download onClick={onClose}><Download /><span><strong>Analysis table</strong><small>Apache Parquet</small></span></a><button onClick={() => onSnapshot(true)}><FileArchive /><span><strong>Compact snapshot</strong><small>Derived data and workspace state</small></span></button><button onClick={() => onSnapshot(false)}><FileArchive /><span><strong>Complete snapshot</strong><small>Include available raw acquisitions</small></span></button></div>;
}

function HomeScreen({ busy, error, recents, onOpen, onImport, onSamples, onSnapshot, onRecent, onSettings }: { busy: boolean; error: string; recents: string[]; onOpen: () => void; onImport: () => void; onSamples: () => void; onSnapshot: () => void; onRecent: (path: string) => void; onSettings: () => void }) {
  return <div className="home-screen"><header className="home-bar"><div className="home-brand"><span className="brand-mark">M</span><strong>MechScape</strong></div><IconButton label="Settings" onClick={onSettings}><Settings2 /></IconButton></header><main className="home-content"><section className="home-intro"><span className="eyebrow">Mechanomics workspace</span><h1>Open an experiment</h1><p>Process AFM acquisitions, inspect every niche, and keep each analysis traceable to its source.</p><div className="home-actions"><button className="button primary large" onClick={onOpen} disabled={busy}><FolderOpen /> Open project</button><button className="button secondary large" onClick={onSamples} disabled={busy}><Library /> Browse samples</button><button className="button secondary large" onClick={onImport} disabled={busy}><Import /> Import raw data</button><button className="button secondary large" onClick={onSnapshot} disabled={busy}><FileArchive /> Open snapshot</button></div>{busy && <div className="opening-state"><span className="spinner" /> Opening experiment</div>}{error && <p className="inline-error" role="alert">{error}</p>}</section><section className="recent-section"><div className="section-title"><h2>Recent projects</h2><span>{recents.length}</span></div><div className="recent-list">{recents.length ? recents.map((path) => <button key={path} className="recent-row" onClick={() => onRecent(path)}><span className="file-icon"><Boxes /></span><span className="recent-copy"><strong>{projectName(path)}</strong><small>{path}</small></span><Clock3 /></button>) : <div className="empty-recents"><Boxes /><strong>No recent projects</strong><span>Open a project store, import an acquisition folder, or inspect a portable snapshot.</span></div>}</div></section></main></div>;
}

function QiImageLayerControls(props: {
  summary: ProjectSummary; qiRois: QiRoiCollection | null;
  showQiImages: boolean; onShowQiImages: (value: boolean) => void; qiChannel: string; onQiChannel: (value: string) => void;
  qiImageOpacity: number; onQiImageOpacity: (value: number) => void; qiImagePalette: string; onQiImagePalette: (value: string) => void;
  qiSharedContrast: boolean; onQiSharedContrast: (value: boolean) => void; qiRange: QiChannelRange | null;
  qiLogScale: boolean; onQiLogScale: (value: boolean) => void;
}) {
  const channels = [...new Set([...(props.summary.qi_channels ?? []), ...(props.qiRois?.rois.flatMap((roi) => roi.channels) ?? [])])];
  const label = (name: string) => props.qiRois?.channel_meta[name]?.label ?? readable(name);
  return <div className="qi-image-layer">
    <label className="layer-row"><input type="checkbox" checked={props.showQiImages} onChange={(event) => props.onShowQiImages(event.target.checked)} /><span className="layer-swatch qi-image-swatch" />QI images on canvas<small>{props.summary.n_qi_positioned}</small></label>
    {props.showQiImages && <div className="qi-image-options">
      <label className="mini-slider"><span>Channel</span><select aria-label="QI image channel" value={props.qiChannel} onChange={(event) => props.onQiChannel(event.target.value)}>{channels.map((name) => <option key={name} value={name}>{label(name)}</option>)}</select></label>
      <label className="mini-slider"><span>Palette</span><select aria-label="QI image palette" value={props.qiImagePalette} onChange={(event) => props.onQiImagePalette(event.target.value)}><option value="viridis">Viridis</option><option value="cividis">Cividis</option><option value="magma">Magma</option><option value="gray">Gray</option></select></label>
      <ControlSlider label="QI opacity" value={props.qiImageOpacity} min={0} max={1} step={0.05} onChange={props.onQiImageOpacity} />
      <label className="layer-row qi-contrast-toggle" title="Use one pooled P2–P98 range for every map so colours are comparable between ROIs"><input type="checkbox" checked={props.qiSharedContrast} onChange={(event) => props.onQiSharedContrast(event.target.checked)} />Shared contrast across maps</label>
      <label className="layer-row qi-contrast-toggle" title="Colour by log10 of the value; non-positive pixels are left transparent"><input type="checkbox" checked={props.qiLogScale} onChange={(event) => props.onQiLogScale(event.target.checked)} />Log scale</label>
    </div>}
  </div>;
}
function ControlSlider({ label, value, min, max, step, onChange }: { label: string; value: number; min: number; max: number; step: number; onChange: (value: number) => void }) { return <label className="control-slider"><span>{label}</span><input type="range" value={value} min={min} max={max} step={step} onChange={(event) => onChange(Number(event.target.value))} /><output>{value.toFixed(step < 1 ? 2 : 0)}</output></label>; }
function IconButton({ label, children, onClick, disabled }: { label: string; children: React.ReactNode; onClick?: () => void; disabled?: boolean }) { return <button className="icon-button" title={label} aria-label={label} onClick={onClick} disabled={disabled}>{children}</button>; }
function readRecents(): string[] { try { return JSON.parse(localStorage.getItem(RECENTS_KEY) ?? "[]") as string[]; } catch { return []; } }
function readQiRotations(value: unknown): Record<string, number> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  return Object.fromEntries(Object.entries(value).flatMap(([id, angle]) => {
    const numeric = Number(angle);
    return Number.isFinite(numeric) ? [[id, normalizeQiRotation(numeric)]] : [];
  }));
}
function updateQiRotation(current: Record<string, number>, roiId: string, angle: number) {
  const next = { ...current };
  const normalized = normalizeQiRotation(angle);
  if (normalized === DEFAULT_QI_ROTATION) delete next[roiId];
  else next[roiId] = normalized;
  return next;
}
function normalizeQiRotation(value: number) {
  const wrapped = ((value + 180) % 360 + 360) % 360 - 180;
  return Object.is(wrapped, -0) ? 0 : wrapped;
}
function projectName(path: string) { return (path.replace(/\\/g, "/").split("/").filter(Boolean).at(-1) ?? path).replace(".mscape.zarr", "").replace(".mscape-project", "").replace(".mscape", ""); }
function readable(value: string) { return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()); }
function formatSampling(x: number, y: number) {
  const number = (value: number) => Number(value.toFixed(2)).toLocaleString();
  return Math.abs(x - y) <= Math.max(0.000001, Math.max(x, y) * 0.01)
    ? `${number(x)} µm`
    : `${number(x)} × ${number(y)} µm`;
}
