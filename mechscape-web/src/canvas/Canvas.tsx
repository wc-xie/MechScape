import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DeckGL from "@deck.gl/react";
import { OrthographicView, OrthographicViewport } from "@deck.gl/core";
import { BitmapLayer, LineLayer, PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import {
  BoxSelect,
  Brush,
  Eraser,
  Focus,
  Hand,
  LassoSelect,
  LocateFixed,
  MousePointer2,
  Move,
  Redo2,
  RotateCcw,
  ScanSearch,
  Undo2,
} from "lucide-react";
import { api, AutoRegistrationCandidate, DeletedNiche, QiCanvasImages, ImageMeta, InterpolationImageMeta, MicroscopyLayer, ModalityLayer, SpatialSpot, QiImageMeta, QiRoi, QiRoiCollection, ScanAcquisition, ScanCatalog, ScanImageMeta, SiteFeature, SitesCollection } from "../api/client";
import { LandmarkHandle } from "../registration/LandmarkHandle";
import { restoreLandmarkPairs } from "../registration/landmarks";
import { useLandmarkGestureGuard } from "../registration/useLandmarkGestureGuard";
import { useAnnotations } from "../annotations/useAnnotations";

export interface LandmarkPair {
  imagePx: [number, number] | null;
  siteUm: [number, number] | null;
  siteId?: string;
}

export type SelectionTool = "pan" | "click" | "rectangle" | "lasso" | "brush" | "move" | "erase";
export type SelectionMode = "replace" | "add" | "subtract";
type CoordinateSystem = "stage_um" | "registered";

interface Gesture {
  points: Array<[number, number]>;
  mode: SelectionMode;
}

/** A pending, unsaved niche placement in stage micrometres. */
interface PositionDraft {
  x: number;
  y: number;
  /** Server position when the edit started, used for vectors and discard. */
  baseX: number;
  baseY: number;
}

type PositionDrafts = Record<string, PositionDraft>;

/** One undoable state of every pending (unsaved) niche edit. */
interface EditSnapshot {
  positions: PositionDrafts;
  deletes: Set<string>;
  restores: Set<string>;
}

interface SiteDrag {
  ids: string[];
  start: [number, number];
  origins: Record<string, [number, number]>;
  bases: Record<string, [number, number]>;
}

type MicroscopyDrag = {
  mode: "move";
  start: [number, number];
  affine: number[][];
} | {
  mode: "resize";
  corner: number;
  start: [number, number];
  affine: number[][];
};

export function Canvas({
  projectKey,
  coordSystem,
  onCoordSystem,
  landmarks,
  onLandmarks,
  registered,
  readOnly,
  onRegistered,
  channel,
  onChannel,
  selection,
  onSelection,
  selectedSite,
  onSelectedSite,
  onHoverSite,
  tool,
  onTool,
  scale,
  clip,
  imageOpacity,
  pointSize,
  showImage,
  showSites,
  qiRois,
  showQiRois,
  selectedQi,
  onSelectedQi,
  qiOverlay,
  showQiOverlay,
  qiImages = null,
  scanCatalog = { schema_version: "", collections: [], acquisitions: [], channel_specs: [], frequencies_hz: [], warnings: [], coordinate_system: "stage_um" },
  activeCollectionId = "",
  scanFrequency,
  showScans = true,
  scanOpacity = 0.88,
  scanPalette = "viridis",
  selectedScan = null,
  onSelectedScan = () => undefined,
  scanOverlay = null,
  interpolationOverlay = null,
  interpolationOpacity = 0.72,
  onSites,
  microscopyLayers = [],
  microscopyVisibility = {},
  microscopyOpacity = {},
  microscopyChannel = {},
  microscopyAdjustmentId = null,
  onMicroscopyAdjustment = () => undefined,
  onMicroscopyAdjusted = () => undefined,
  initialRegistrationMode = false,
  refreshToken = 0,
  onSitePositionsSaved = () => undefined,
  spatialSpotOverlays = [],
  onSelectedSpatialSpot = () => undefined,
}: {
  projectKey: string;
  coordSystem: CoordinateSystem;
  onCoordSystem: (coordinateSystem: CoordinateSystem) => void;
  landmarks: LandmarkPair[];
  onLandmarks: (landmarks: LandmarkPair[]) => void;
  registered: boolean;
  readOnly: boolean;
  onRegistered: () => void | Promise<void>;
  channel: string;
  onChannel: (channel: string) => void;
  selection: Set<string>;
  onSelection: (ids: string[], mode: SelectionMode) => void;
  selectedSite: string | null;
  onSelectedSite: (id: string | null) => void;
  onHoverSite: (id: string | null) => void;
  tool: SelectionTool;
  onTool: (tool: SelectionTool) => void;
  scale: "linear" | "log";
  clip: [number, number];
  imageOpacity: number;
  pointSize: number;
  showImage: boolean;
  showSites: boolean;
  qiRois: QiRoiCollection | null;
  showQiRois: boolean;
  selectedQi: string | null;
  onSelectedQi: (id: string | null) => void;
  qiOverlay: { meta: QiImageMeta; url: string } | null;
  showQiOverlay: boolean;
  qiImages?: QiCanvasImages | null;
  scanCatalog?: ScanCatalog;
  activeCollectionId?: string;
  scanFrequency?: number;
  showScans?: boolean;
  scanOpacity?: number;
  scanPalette?: string;
  selectedScan?: string | null;
  onSelectedScan?: (id: string | null) => void;
  scanOverlay?: { meta: ScanImageMeta; url: string } | null;
  interpolationOverlay?: { meta: InterpolationImageMeta; url: string } | null;
  interpolationOpacity?: number;
  onSites: (sites: SitesCollection) => void;
  microscopyLayers?: MicroscopyLayer[];
  microscopyVisibility?: Record<string, boolean>;
  microscopyOpacity?: Record<string, number>;
  microscopyChannel?: Record<string, string>;
  microscopyAdjustmentId?: string | null;
  onMicroscopyAdjustment?: (id: string | null) => void;
  onMicroscopyAdjusted?: () => void;
  initialRegistrationMode?: boolean;
  refreshToken?: number;
  onSitePositionsSaved?: () => void;
  spatialSpotOverlays?: Array<{ layer: ModalityLayer; spots: SpatialSpot[] }>;
  onSelectedSpatialSpot?: (layer: ModalityLayer, spot: SpatialSpot) => void;
}) {
  const deckRef = useRef<any>(null);
  const landmarkGesture = useLandmarkGestureGuard();
  const surfaceRef = useRef<HTMLDivElement>(null);
  const [image, setImage] = useState<{ meta: ImageMeta; url: string } | null>(null);
  const [sites, setSites] = useState<SitesCollection | null>(null);
  const [flipY, setFlipY] = useState(false);
  const [registrationMode, setRegistrationMode] = useState(initialRegistrationMode);
  const [method, setMethod] = useState("landmark_affine");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [gesture, setGesture] = useState<Gesture | null>(null);
  const [surfaceSize, setSurfaceSize] = useState({ width: 700, height: 700 });
  const [viewState, setViewState] = useState<any>({ target: [0, 0, 0], zoom: 0 });
  const [tissueDraftAffine, setTissueDraftAffine] = useState<number[][] | null>(null);
  const [microscopyDraftAffine, setMicroscopyDraftAffine] = useState<number[][] | null>(null);
  const [microscopyAdjustMessage, setMicroscopyAdjustMessage] = useState("");
  const [microscopyDragging, setMicroscopyDragging] = useState(false);
  const [microscopyResizeCorner, setMicroscopyResizeCorner] = useState<number | null>(null);
  const [autoCandidate, setAutoCandidate] = useState<AutoRegistrationCandidate | null>(null);
  const [autoVariant, setAutoVariant] = useState<"current" | "affine" | "deformable">("current");
  const [autoBusy, setAutoBusy] = useState(false);
  const [autoJobId, setAutoJobId] = useState<string | null>(null);
  const [autoProgress, setAutoProgress] = useState(0);
  const [autoProgressMessage, setAutoProgressMessage] = useState("");
  const [autoPreviewOpacity, setAutoPreviewOpacity] = useState(0.72);
  const tissueAdjustOriginalAffine = useRef<number[][] | null>(null);
  const microscopyAdjustOriginalAffine = useRef<number[][] | null>(null);
  const microscopyDrag = useRef<MicroscopyDrag | null>(null);
  const lastFocusedQi = useRef<string | null>(null);
  const initialFitDone = useRef(false);
  const [positionDrafts, setPositionDrafts] = useState<PositionDrafts>({});
  const [deleteMarks, setDeleteMarks] = useState<Set<string>>(() => new Set());
  const [restoreMarks, setRestoreMarks] = useState<Set<string>>(() => new Set());
  const [deletedNiches, setDeletedNiches] = useState<DeletedNiche[]>([]);
  const [positionUndo, setPositionUndo] = useState<EditSnapshot[]>([]);
  const [positionRedo, setPositionRedo] = useState<EditSnapshot[]>([]);
  const eraseDrag = useRef<{ unmark: boolean } | null>(null);
  const [siteDragDelta, setSiteDragDelta] = useState<{ ids: string[]; dx: number; dy: number } | null>(null);
  const [positionBusy, setPositionBusy] = useState(false);
  const [positionMessage, setPositionMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [sitesRevision, setSitesRevision] = useState(0);
  const siteDrag = useRef<SiteDrag | null>(null);
  const tissueManualMode = registrationMode && method === "manual_affine";
  const microscopyAdjustmentLayer = useMemo(
    () => microscopyLayers.find((layer) => layer.id === microscopyAdjustmentId) ?? null,
    [microscopyAdjustmentId, microscopyLayers],
  );

  useEffect(() => {
    if (!microscopyAdjustmentId || !microscopyAdjustmentLayer) {
      microscopyAdjustOriginalAffine.current = null;
      microscopyDrag.current = null;
      setMicroscopyDraftAffine(null);
      setMicroscopyAdjustMessage("");
      setMicroscopyDragging(false);
      setMicroscopyResizeCorner(null);
      setAutoCandidate(null);
      setAutoVariant("current");
      setAutoBusy(false);
      setAutoJobId(null);
      setAutoProgress(0);
      setAutoProgressMessage("");
      return;
    }
    const affine = cloneAffine(microscopyAdjustmentLayer.display_transform?.affine);
    microscopyAdjustOriginalAffine.current = affine;
    setMicroscopyDraftAffine(cloneAffine(affine));
    setMicroscopyAdjustMessage("");
    setMicroscopyDragging(false);
    setMicroscopyResizeCorner(null);
    setAutoCandidate(null);
    setAutoVariant("current");
    setAutoBusy(false);
    setAutoJobId(null);
    setAutoProgress(0);
    setAutoProgressMessage("");
    setRegistrationMode(false);
  // Parent job polling recreates microscopy layer objects even when the saved
  // transform is unchanged.  Resetting on object identity used to erase a
  // completed automatic candidate at exactly the moment the job count
  // refreshed.  A registration revision is the persisted state boundary we
  // actually need to observe.
  }, [microscopyAdjustmentId, microscopyAdjustmentLayer?.registration_revision]);

  useEffect(() => {
    const surface = surfaceRef.current;
    if (!surface) return;
    const update = () => setSurfaceSize({ width: surface.clientWidth, height: surface.clientHeight });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(surface);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let objectUrl: string | null = null;
    setImage(null);
    setMessage("");
    api.imageMeta(projectKey, coordSystem).then((result) => {
      setImage(result);
      objectUrl = result.url;
    }).catch((cause) => setMessage(String(cause)));
    return () => {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [projectKey, coordSystem, registered, refreshToken]);

  useEffect(() => {
    if (!tissueManualMode) {
      tissueAdjustOriginalAffine.current = null;
      setTissueDraftAffine(null);
      return;
    }
    if (!image) return;
    const affine = cloneAffine(image.meta.affine);
    tissueAdjustOriginalAffine.current = affine;
    setTissueDraftAffine(cloneAffine(affine));
    microscopyDrag.current = null;
    setMicroscopyAdjustMessage("");
    setMicroscopyDragging(false);
    setMicroscopyResizeCorner(null);
  }, [image, tissueManualMode]);

  useEffect(() => {
    const activeCollection = scanCatalog.collections.find((item) => item.id === activeCollectionId);
    let bbox = "";
    let overview = false;
    if (activeCollection) {
      const sampling = Math.min(activeCollection.sampling_x_um, activeCollection.sampling_y_um);
      const pixelScaleThreshold = Math.log2(3 / Math.max(sampling, 0.001));
      overview = viewState.zoom < pixelScaleThreshold;
      // Orthographic world units are micrometres. Deriving the visible bounds
      // from camera state avoids asking DeckGL for a viewport during its first
      // passive-effect pass, before the Deck instance is fully initialized.
      const unitsPerPixel = 1 / Math.pow(2, Number(viewState.zoom) || 0);
      const targetX = Number(viewState.target?.[0] ?? 0);
      const targetY = Number(viewState.target?.[1] ?? 0);
      const halfWidth = surfaceSize.width * unitsPerPixel / 2;
      const halfHeight = surfaceSize.height * unitsPerPixel / 2;
      bbox = `${targetX - halfWidth},${targetY - halfHeight},${targetX + halfWidth},${targetY + halfHeight}`;
    }
    const timer = window.setTimeout(() => api.sites(
      projectKey,
      activeCollectionId,
      activeCollection?.frequencies_hz.length ? scanFrequency : undefined,
      bbox,
      channel,
      overview ? 6_000 : 100_000,
    ).then((result) => {
      setSites(result);
      onSites(result);
      if (!channel && result.channels.length) onChannel(result.channels[0]);
    }).catch((cause) => setMessage(String(cause))), 140);
    return () => window.clearTimeout(timer);
  }, [activeCollectionId, channel, onChannel, onSites, projectKey, refreshToken, scanCatalog.collections, scanFrequency, sitesRevision, surfaceSize.height, surfaceSize.width, viewState.zoom, viewState.target]);

  useEffect(() => {
    let stopped = false;
    api.deletedSites(projectKey)
      .then((result) => { if (!stopped) setDeletedNiches(result.niches); })
      .catch(() => { if (!stopped) setDeletedNiches([]); });
    return () => { stopped = true; };
  }, [projectKey, refreshToken, sitesRevision]);

  // Success confirmations fade on their own; errors stay until dismissed.
  useEffect(() => {
    if (!positionMessage || positionMessage.error) return;
    const timer = window.setTimeout(() => setPositionMessage(null), 6000);
    return () => window.clearTimeout(timer);
  }, [positionMessage]);

  // Unsaved placements belong to one project; never carry them across.
  useEffect(() => {
    siteDrag.current = null;
    eraseDrag.current = null;
    setSiteDragDelta(null);
    setPositionDrafts({});
    setDeleteMarks(new Set());
    setRestoreMarks(new Set());
    setPositionUndo([]);
    setPositionRedo([]);
    setPositionMessage(null);
  }, [projectKey]);

  useEffect(() => {
    const cancel = (event: KeyboardEvent) => {
      if (event.key === "Escape") setGesture(null);
    };
    window.addEventListener("keydown", cancel);
    return () => window.removeEventListener("keydown", cancel);
  }, []);

  const fittedViewState = useMemo(() => {
    const coordinates = sites?.features.map((feature) => feature.geometry.coordinates) ?? [];
    const scanCoordinates = scanCatalog.acquisitions
      .filter((scan) => !activeCollectionId || scan.collection_id === activeCollectionId)
      .flatMap((scan) => scan.corners ?? []);
    const fallbackCoordinates = scanCoordinates.length ? scanCoordinates : coordinates;
    const bounds = image?.meta.bounds_um ?? (fallbackCoordinates.length ? {
      min_x: Math.min(...fallbackCoordinates.map((point) => point[0])),
      max_x: Math.max(...fallbackCoordinates.map((point) => point[0])),
      min_y: Math.min(...fallbackCoordinates.map((point) => point[1])),
      max_y: Math.max(...fallbackCoordinates.map((point) => point[1])),
    } : null);
    if (!bounds) return { target: [0, 0, 0] as [number, number, number], zoom: 0 };
    const span = Math.max(bounds.max_x - bounds.min_x, bounds.max_y - bounds.min_y, 1);
    const fitPixels = Math.max(1, Math.min(surfaceSize.width, surfaceSize.height) * 0.82);
    return {
      target: [(bounds.min_x + bounds.max_x) / 2, (bounds.min_y + bounds.max_y) / 2, 0] as [number, number, number],
      zoom: Math.log2(fitPixels / span),
    };
  }, [activeCollectionId, image, scanCatalog.acquisitions, sites, surfaceSize]);
  useEffect(() => {
    if (initialFitDone.current || (!image && !sites?.features.length && !scanCatalog.acquisitions.some((scan) => scan.corners?.length))) return;
    initialFitDone.current = true;
    setViewState(fittedViewState);
  }, [fittedViewState, image, scanCatalog.acquisitions, sites]);

  useEffect(() => {
    if (!selectedQi || !qiRois) {
      lastFocusedQi.current = null;
      return;
    }
    if (lastFocusedQi.current === selectedQi) return;
    const roi = qiRois.rois.find((item) => item.id === selectedQi);
    if (!roi?.corners?.length) return;
    lastFocusedQi.current = selectedQi;
    const xs = roi.corners.map((corner) => corner[0]);
    const ys = roi.corners.map((corner) => corner[1]);
    const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 1);
    const fitPixels = Math.max(1, Math.min(surfaceSize.width, surfaceSize.height) * 0.55);
    setViewState((current: any) => ({
      ...current,
      target: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, 0],
      zoom: Math.log2(fitPixels / span),
    }));
  }, [qiRois, selectedQi, surfaceSize.height, surfaceSize.width]);

  const valueRange = useMemo(() => {
    if (!sites || !channel) return null;
    const population = sites.value_range?.[scale];
    if (population?.length === 101) return { low: percentile(population, clip[0]), high: percentile(population, clip[1]) };
    const values = sites.features
      .map((feature) => feature.properties[channel])
      .filter((value): value is number => typeof value === "number" && Number.isFinite(value) && (scale !== "log" || value > 0))
      .map((value) => scale === "log" ? Math.log10(value) : value)
      .sort((left, right) => left - right);
    if (!values.length) return null;
    return {
      low: percentile(values, clip[0]),
      high: percentile(values, clip[1]),
    };
  }, [channel, clip, scale, sites]);

  const colorFor = useCallback((feature: SiteFeature): [number, number, number, number] => {
    const id = String(feature.properties.niche_id);
    if (selection.has(id)) return [239, 246, 247, 255];
    const raw = feature.properties[channel];
    if (typeof raw !== "number" || !Number.isFinite(raw) || (scale === "log" && raw <= 0) || !valueRange) return [130, 139, 140, 150];
    const value = scale === "log" ? Math.log10(raw) : raw;
    return cividis((value - valueRange.low) / (valueRange.high - valueRange.low || 1));
  }, [channel, scale, selection, valueRange]);

  const sitePosition = useCallback((feature: SiteFeature): [number, number] => {
    const draft = positionDrafts[String(feature.properties.niche_id)];
    return draft ? [draft.x, draft.y] : feature.geometry.coordinates;
  }, [positionDrafts]);

  const activeScanCollection = scanCatalog.collections.find((item) => item.id === activeCollectionId);
  const activeQiScanImages = useMemo(() => {
    if (activeScanCollection?.method !== "qi" || !channel) return [];
    return scanCatalog.acquisitions.filter((scan) => {
      if (scan.collection_id !== activeCollectionId || !scan.positioned || !scan.corners) return false;
      return scan.channels.some((candidate) => candidate.quantity === channel && (
        candidate.frequency_hz === null
        || scanFrequency === undefined
        || Math.abs(candidate.frequency_hz - scanFrequency) <= 1e-6
      ));
    });
  }, [activeCollectionId, activeScanCollection?.method, channel, scanCatalog.acquisitions, scanFrequency]);

  const qiImagesOn = Boolean(qiImages?.visible && qiImages.channel && qiRois?.rois.some((roi) => roi.positioned));
  const layers = useMemo(() => {
    const result: any[] = [];
    if (image && showImage) {
      const affine = tissueManualMode && tissueDraftAffine ? tissueDraftAffine : image.meta.affine;
      result.push(new BitmapLayer({
        id: "tissue",
        image: image.url,
        bounds: bitmapImageCorners(affine, image.meta.full_width, image.meta.full_height, flipY),
        opacity: imageOpacity,
      }));
    }
    // Microscopy is a contextual image layer. Keep it below QI images,
    // QI footprints, and mechanomics sites so those analysis layers remain
    // visible even when an opaque RGB slide is enabled.
    microscopyLayers.filter((layer) => layer.id === microscopyAdjustmentId
      ? !layer.offline && !layer.source_changed
      : microscopyVisibility[layer.id] && layer.registered && !layer.offline && !layer.source_changed && !layer.registration?.stale).forEach((layer) => {
      const automaticTransform = layer.id === microscopyAdjustmentId && autoCandidate
        ? autoVariant === "affine"
          ? autoCandidate.variants.affine
          : autoVariant === "deformable"
            ? autoCandidate.variants.deformable
            : null
        : null;
      const displayLayer = automaticTransform ? {
        ...layer,
        display_transform: {
          ...layer.display_transform,
          affine: automaticTransform.affine,
          thin_plate_spline: automaticTransform.thin_plate_spline,
        },
      } : layer.id === microscopyAdjustmentId && microscopyDraftAffine ? {
        ...layer,
        display_transform: { ...layer.display_transform, affine: microscopyDraftAffine, thin_plate_spline: null },
      } : layer;
      const channel = microscopyChannel[layer.id] || layer.default_channel || "composite";
      const opacity = automaticTransform ? autoPreviewOpacity : microscopyOpacity[layer.id] ?? 0.85;
      result.push(...microscopyBitmapLayers(displayLayer, projectKey, channel, opacity, viewState, surfaceSize));
    });
    if (interpolationOverlay?.meta.corners) {
      result.push(new BitmapLayer({
        id: "spatial-interpolation",
        image: interpolationOverlay.url,
        bounds: interpolationOverlay.meta.corners,
        opacity: interpolationOpacity,
      }));
    }
    // High-resolution QI maps drawn in place: one bitmap per positioned ROI,
    // above tissue/microscopy context and below footprints and niches.
    if (qiImagesOn && qiRois) {
      qiRois.rois.forEach((roi) => {
        if (!roi.positioned || !roi.channels.includes(qiImages!.channel)) return;
        const corners = roi.channel_corners?.[qiImages!.channel] ?? roi.corners;
        if (!corners) return;
        result.push(new BitmapLayer({
          id: `qi-image-${roi.id}`,
          image: api.qiImageUrl(
            projectKey,
            roi.id,
            qiImages!.channel,
            coordSystem,
            2,
            98,
            qiImages!.palette,
            qiImages!.range ? { vmin: qiImages!.range.value_min, vmax: qiImages!.range.value_max } : null,
            qiImages!.log,
          ),
          bounds: corners,
          opacity: qiImages!.opacity,
          pickable: !registrationMode,
          onClick: () => {
            if (tool !== "click") return;
            onSelectedSite(null);
            onSelectedScan(null);
            onSelectedQi(roi.id);
          },
        }));
      });
    }
    // QI acquisitions are inherently dense scalar images. Render the complete
    // positioned collection as a lightweight image mosaic instead of covering
    // the tissue with thousands of redundant point glyphs.
    if (showScans && activeScanCollection?.method === "qi") {
      activeQiScanImages.forEach((scan) => {
        result.push(new BitmapLayer({
          id: `scan-raster-${scan.id}`,
          image: api.scanImageUrl(
            projectKey,
            scan.id,
            channel,
            coordSystem,
            scanFrequency,
            clip[0],
            clip[1],
            scanPalette,
            refreshToken,
          ),
          bounds: scan.corners!,
          opacity: scanOpacity,
          pickable: !registrationMode,
          onClick: () => {
            if (tool !== "click") return;
            onSelectedSite(null);
            onSelectedQi(null);
            onSelectedScan(scan.id);
          },
        }));
      });
    }
    if (scanOverlay && showScans && activeScanCollection?.method !== "qi" && scanOverlay.meta.corners) {
      result.push(new BitmapLayer({
        id: "selected-scan-raster",
        image: scanOverlay.url,
        bounds: scanOverlay.meta.corners,
        opacity: 0.92,
      }));
    }
    if (scanCatalog.acquisitions.length && showScans) {
      result.push(new PolygonLayer<ScanAcquisition>({
        id: "scan-footprints",
        data: scanCatalog.acquisitions.filter((scan) => scan.collection_id === activeCollectionId && scan.corners),
        getPolygon: (scan) => scan.corners!,
        filled: true,
        getFillColor: (scan) => scan.id === selectedScan ? [255, 255, 255, 24] : [0, 0, 0, 0],
        stroked: true,
        getLineColor: (scan) => scan.id === selectedScan ? [255, 255, 255, 255] : scan.method === "qi" ? [86, 180, 233, 220] : [0, 158, 115, 220],
        getLineWidth: (scan) => scan.id === selectedScan ? 3 : 1.4,
        lineWidthUnits: "pixels",
        pickable: !registrationMode,
        onClick: ({ object }) => {
          if (!object || tool !== "click") return;
          onSelectedSite(null);
          onSelectedQi(null);
          onSelectedScan(object.id);
        },
        updateTriggers: { getFillColor: [selectedScan], getLineColor: [selectedScan], getLineWidth: [selectedScan] },
      }));
    }
    // The inspector preview duplicates the canvas mosaic; draw it only when the
    // mosaic is off so two differently scaled copies never overlap.
    if (qiOverlay && showQiOverlay && !qiImagesOn && qiOverlay.meta.corners) {
      result.push(new BitmapLayer({
        id: "qi-overlay",
        image: qiOverlay.url,
        bounds: qiOverlay.meta.corners,
        opacity: 0.9,
      }));
    }
    if (qiRois && showQiRois) {
      result.push(new PolygonLayer<QiRoi>({
        id: "qi-rois",
        data: qiRois.rois.filter((roi) => roi.corners),
        getPolygon: (roi) => roi.corners!,
        filled: true,
        getFillColor: (roi) => roi.id === selectedQi ? [255, 255, 255, 28] : [0, 0, 0, 0],
        stroked: true,
        getLineColor: (roi) => qiColor(roi.label, roi.id === selectedQi),
        getLineWidth: (roi) => roi.id === selectedQi ? 3 : 1.5,
        lineWidthUnits: "pixels",
        pickable: !registrationMode,
        onClick: ({ object }) => {
          if (!object || tool !== "click") return;
          onSelectedSite(null);
          onSelectedQi(object.id);
        },
        updateTriggers: {
          getFillColor: [selectedQi],
          getLineColor: [selectedQi],
          getLineWidth: [selectedQi],
        },
      }));
    }
    if (sites && activeScanCollection?.method !== "qi" && (scanCatalog.collections.length ? showScans : showSites)) {
      result.push(new ScatterplotLayer<SiteFeature>({
        id: "sites",
        data: sites.features,
        getPosition: sitePosition,
        getRadius: (feature) => selection.has(String(feature.properties.niche_id))
          ? pointSize + 2
          : sites.truncated ? Math.min(pointSize, 3) : pointSize,
        radiusUnits: "pixels",
        getFillColor: (feature) => deleteMarks.has(String(feature.properties.niche_id)) ? [214, 69, 65, 70] : colorFor(feature),
        stroked: true,
        getLineColor: (feature) => {
          const id = String(feature.properties.niche_id);
          if (deleteMarks.has(id)) return [240, 90, 75, 255];
          if (id === selectedSite) return [20, 27, 28, 255];
          if (positionDrafts[id]) return [239, 173, 96, 255];
          if (selection.has(id)) return [20, 27, 28, 255];
          if (feature.properties.mechanical_quality === "review_required") return [175, 84, 20, 255];
          if (feature.properties.mechanical_quality === "not_assessed") return [66, 66, 66, 255];
          return feature.properties.position_edited ? [239, 173, 96, 200] : [245, 248, 248, 175];
        },
        lineWidthUnits: "pixels",
        getLineWidth: (feature) => {
          const id = String(feature.properties.niche_id);
          if (id === selectedSite) return 2.5;
          if (deleteMarks.has(id)) return 2;
          return positionDrafts[id] ? 2 : ["review_required", "not_assessed"].includes(String(feature.properties.mechanical_quality)) ? 1.5 : feature.properties.position_edited ? 1.25 : 0.75;
        },
        pickable: true,
        updateTriggers: {
          getPosition: [positionDrafts],
          getFillColor: [channel, scale, valueRange?.low, valueRange?.high, selection, deleteMarks],
          getLineColor: [selection, selectedSite, positionDrafts, deleteMarks],
          getLineWidth: [selectedSite, positionDrafts, deleteMarks],
          getRadius: [selection, pointSize, sites.truncated],
        },
        onHover: ({ object }) => onHoverSite(object ? String(object.properties.niche_id) : null),
        onClick: ({ object }: any, event: any) => {
          if (!object) return;
          const id = String(object.properties.niche_id);
          if (registrationMode) {
            if (readOnly || busy || tissueManualMode || landmarkGesture.ignoreClick()) return;
            const position = object.geometry.coordinates as [number, number];
            const next = [...landmarks];
            const open = next.findIndex((pair) => pair.siteUm === null && pair.imagePx !== null);
            if (open >= 0) next[open] = { ...next[open], siteUm: position, siteId: id };
            else next.push({ imagePx: null, siteUm: position, siteId: id });
            onLandmarks(next);
            return;
          }
          const source = event?.srcEvent as MouseEvent | undefined;
          if (tool === "erase") {
            if (!readOnly) toggleDeleteMarks([id], source?.altKey ? "unmark" : "toggle");
            return;
          }
          if (tool !== "click" && tool !== "move") return;
          onSelection([id], source?.altKey ? "subtract" : source?.shiftKey ? "add" : "replace");
          onSelectedSite(id);
        },
      }));
    }
    for (const overlay of spatialSpotOverlays) {
      result.push(new ScatterplotLayer<SpatialSpot>({
        id: `st-overlay-${overlay.layer.id}`,
        data: overlay.spots,
        getPosition: (spot) => [spot.x, spot.y],
        getRadius: Math.max(2, pointSize / 3),
        radiusUnits: "pixels",
        filled: true,
        getFillColor: overlay.layer.modality === "spatial_metabolomics" ? [0, 158, 115, 205] : [190, 76, 38, 205],
        stroked: true,
        getLineColor: [255, 255, 255, 150],
        getLineWidth: 0.7,
        lineWidthUnits: "pixels",
        pickable: !registrationMode,
        onClick: ({ object }) => { if (object && tool === "click") onSelectedSpatialSpot(overlay.layer, object); },
      }));
    }
    result.push(new ScatterplotLayer({
      id: "landmarks",
      data: (registrationMode && !tissueManualMode ? [] : landmarks).flatMap((pair, index) => {
        const points: Array<{ position: [number, number]; kind: string; index: number }> = [];
        if (pair.siteUm) points.push({ position: pair.siteUm, kind: "site", index });
        if (pair.imagePx && image) points.push({ position: pxToUm(pair.imagePx, image.meta, flipY), kind: "image", index });
        return points;
      }),
      getPosition: (datum: any) => datum.position,
      getRadius: 9,
      radiusUnits: "pixels",
      getFillColor: (datum: any) => datum.kind === "site" ? [48, 154, 126, 240] : [217, 125, 53, 240],
      stroked: true,
      getLineColor: [255, 255, 255, 255],
      lineWidthUnits: "pixels",
      getLineWidth: 1.5,
    }));
    return result;
  }, [activeCollectionId, activeQiScanImages, activeScanCollection?.method, autoCandidate, autoPreviewOpacity, autoVariant, channel, clip, colorFor, coordSystem, flipY, image, imageOpacity, landmarks, microscopyAdjustmentId, microscopyChannel, microscopyDraftAffine, microscopyLayers, microscopyOpacity, microscopyVisibility, onHoverSite, onLandmarks, onSelectedQi, onSelectedScan, onSelectedSite,
    interpolationOpacity, interpolationOverlay, qiImages, qiImagesOn, onSelection, pointSize, projectKey, qiOverlay, qiRois, registrationMode, scanCatalog, scanFrequency, scanOpacity, scanPalette, scanOverlay, selectedQi, selectedScan, selectedSite, selection, showImage,
    showQiOverlay, showQiRois, showScans, showSites, sites, sitePosition, positionDrafts, deleteMarks, readOnly, busy, surfaceSize, tissueDraftAffine, tissueManualMode, tool, valueRange, viewState, spatialSpotOverlays, onSelectedSpatialSpot, landmarkGesture.ignoreClick]);

  const siteById = useMemo(
    () => new Map((sites?.features ?? []).map((feature) => [String(feature.properties.niche_id), feature])),
    [sites],
  );
  const sitesDisplayed = Boolean(sites && activeScanCollection?.method !== "qi" && (scanCatalog.collections.length ? showScans : showSites));
  const editingAllowed = !readOnly && !registrationMode && !microscopyAdjustmentId;
  const moveToolActive = tool === "move" && editingAllowed;
  const eraseToolActive = tool === "erase" && editingAllowed;
  const visibleDeletedNiches = activeCollectionId
    ? deletedNiches.filter((item) => !item.collection_id || item.collection_id === activeCollectionId)
    : deletedNiches;
  const pendingDeleteCount = deleteMarks.size;
  const pendingRestoreCount = restoreMarks.size;
  const pendingPositionIds = Object.keys(positionDrafts);
  const pendingMaxShift = pendingPositionIds.reduce((largest, id) => {
    const draft = positionDrafts[id];
    return Math.max(largest, Math.hypot(draft.x - draft.baseX, draft.y - draft.baseY));
  }, 0);
  const selectedEditedIds = [...selection].filter((id) => Boolean(siteById.get(id)?.properties.position_edited));
  const pendingMoveCount = pendingPositionIds.filter((id) => !deleteMarks.has(id)).length;
  const pendingEditCount = pendingMoveCount + pendingDeleteCount + pendingRestoreCount;
  const selectedLoadedIds = [...selection].filter((id) => siteById.has(id));

  const positionEditLayers = useMemo(() => {
    const result: any[] = [];
    if (!sites || !sitesDisplayed) return result;
    // Displacement vectors from the acquisition position to the placed centre:
    // orange for unsaved edits, muted for edits already persisted.
    const vectors: Array<{ from: [number, number]; to: [number, number]; pending: boolean }> = [];
    sites.features.forEach((feature) => {
      const id = String(feature.properties.niche_id);
      const draft = positionDrafts[id];
      const originalX = feature.properties.original_x_um;
      const originalY = feature.properties.original_y_um;
      const acquired: [number, number] | null = typeof originalX === "number" && typeof originalY === "number"
        ? [originalX, originalY]
        : null;
      if (draft) vectors.push({ from: acquired ?? [draft.baseX, draft.baseY], to: [draft.x, draft.y], pending: true });
      else if (acquired && feature.properties.position_edited) vectors.push({ from: acquired, to: feature.geometry.coordinates, pending: false });
    });
    if (vectors.length) {
      result.push(new LineLayer<(typeof vectors)[number]>({
        id: "site-position-vectors",
        data: vectors,
        getSourcePosition: (item) => item.from,
        getTargetPosition: (item) => item.to,
        getColor: (item) => item.pending ? [239, 173, 96, 235] : [239, 173, 96, 120],
        getWidth: (item) => item.pending ? 1.6 : 1,
        widthUnits: "pixels",
      }));
      result.push(new ScatterplotLayer<(typeof vectors)[number]>({
        id: "site-position-origins",
        data: vectors,
        getPosition: (item) => item.from,
        getRadius: 2.5,
        radiusUnits: "pixels",
        filled: false,
        stroked: true,
        getLineColor: [239, 173, 96, 200],
        lineWidthUnits: "pixels",
        getLineWidth: 1,
      }));
    }
    if (deleteMarks.size) {
      // Cross out niches pending deletion; the arm length is fixed in screen
      // pixels so the mark stays legible at every zoom.
      const arm = (pointSize + 3) / Math.pow(2, Number(viewState.zoom) || 0);
      const crosses: Array<{ from: [number, number]; to: [number, number] }> = [];
      sites.features.forEach((feature) => {
        if (!deleteMarks.has(String(feature.properties.niche_id))) return;
        const [x, y] = sitePosition(feature);
        crosses.push({ from: [x - arm, y - arm], to: [x + arm, y + arm] }, { from: [x - arm, y + arm], to: [x + arm, y - arm] });
      });
      result.push(new LineLayer<(typeof crosses)[number]>({
        id: "site-delete-marks",
        data: crosses,
        getSourcePosition: (item) => item.from,
        getTargetPosition: (item) => item.to,
        getColor: [255, 105, 90, 255],
        getWidth: 2,
        widthUnits: "pixels",
      }));
    }
    if ((tool === "erase" || restoreMarks.size) && visibleDeletedNiches.length) {
      result.push(new ScatterplotLayer<DeletedNiche>({
        id: "deleted-ghosts",
        data: visibleDeletedNiches,
        getPosition: (item) => [item.x, item.y],
        getRadius: pointSize,
        radiusUnits: "pixels",
        filled: true,
        getFillColor: (item) => restoreMarks.has(item.niche_id) ? [84, 190, 150, 210] : [240, 90, 75, 28],
        stroked: true,
        getLineColor: (item) => restoreMarks.has(item.niche_id) ? [255, 255, 255, 255] : [240, 90, 75, 190],
        lineWidthUnits: "pixels",
        getLineWidth: 1.25,
        pickable: tool === "erase" && !readOnly,
        onClick: ({ object }: any) => {
          if (!object || tool !== "erase" || readOnly) return;
          toggleRestoreMarks([object.niche_id]);
        },
        updateTriggers: { getFillColor: [restoreMarks], getLineColor: [restoreMarks] },
      }));
    }
    if (siteDragDelta && siteDrag.current) {
      const origins = siteDrag.current.origins;
      result.push(new ScatterplotLayer<{ id: string; position: [number, number] }>({
        id: "site-move-preview",
        data: siteDragDelta.ids.filter((id) => origins[id]).map((id) => ({
          id,
          position: [origins[id][0] + siteDragDelta.dx, origins[id][1] + siteDragDelta.dy] as [number, number],
        })),
        getPosition: (item) => item.position,
        getRadius: pointSize + 2,
        radiusUnits: "pixels",
        getFillColor: [239, 173, 96, 170],
        stroked: true,
        getLineColor: [255, 255, 255, 255],
        lineWidthUnits: "pixels",
        getLineWidth: 1.5,
      }));
    }
    return result;
  }, [deleteMarks, pointSize, positionDrafts, readOnly, restoreMarks, siteDragDelta, sitePosition, sites, sitesDisplayed, tool, viewState.zoom, visibleDeletedNiches]);

  const annotationPopulations = useMemo(() => [
    { id: "mechanomics", name: "Mechanomics", points: (sites?.features ?? []).filter(item => !deleteMarks.has(String(item.properties.niche_id))).map(item => ({ id: String(item.properties.niche_id), point: sitePosition(item) })) },
    ...spatialSpotOverlays.map(overlay => ({ id: overlay.layer.id, name: overlay.layer.name, points: overlay.spots.map(spot => ({ id: spot.barcode, point: [spot.x, spot.y] as [number, number] })) })),
  ], [sites, deleteMarks, sitePosition, spatialSpotOverlays]);
  const annotations = useAnnotations({ projectKey, frame: coordSystem, readOnly, viewState, size: surfaceSize,
    suspended: registrationMode || Boolean(microscopyAdjustmentId) || Object.keys(positionDrafts).length > 0 || deleteMarks.size > 0,
    populations: annotationPopulations, onEnter: () => onTool("pan"),
    layerOptions: [{ id: "mechanomics", name: "Mechanomics" }, { id: "tissue", name: "Tissue image" },
      ...microscopyLayers.map(layer => ({ id: layer.id, name: layer.name })),
      ...spatialSpotOverlays.map(overlay => ({ id: overlay.layer.id, name: overlay.layer.name }))],
    onSelectNiches: ids => onSelection(ids, "replace"),
  });

  const currentEdits = (): EditSnapshot => ({ positions: positionDrafts, deletes: deleteMarks, restores: restoreMarks });

  const applyEdits = (snapshot: EditSnapshot) => {
    setPositionDrafts(snapshot.positions);
    setDeleteMarks(snapshot.deletes);
    setRestoreMarks(snapshot.restores);
  };

  const pushEdit = (next: Partial<EditSnapshot>) => {
    const current = currentEdits();
    setPositionUndo((history) => [...history.slice(-49), current]);
    setPositionRedo([]);
    applyEdits({ ...current, ...next });
    setPositionMessage(null);
  };

  const pushPositionDrafts = (next: PositionDrafts) => pushEdit({ positions: next });

  const toggleDeleteMarks = (ids: string[], mode: "toggle" | "mark" | "unmark") => {
    const next = new Set(deleteMarks);
    ids.forEach((id) => {
      if (mode === "unmark" || (mode === "toggle" && next.has(id))) next.delete(id);
      else next.add(id);
    });
    pushEdit({ deletes: next });
  };

  const toggleRestoreMarks = (ids: string[]) => {
    const next = new Set(restoreMarks);
    ids.forEach((id) => next.has(id) ? next.delete(id) : next.add(id));
    pushEdit({ restores: next });
  };

  /** Brush-erase: collect niches under the pointer while dragging. */
  const eraseAt = (info: any) => {
    const deck = deckRef.current?.deck;
    const drag = eraseDrag.current;
    if (!deck || !drag || !Number.isFinite(info?.x) || !Number.isFinite(info?.y)) return;
    const radius = 10;
    const hits = deck.pickObjects({ x: info.x - radius, y: info.y - radius, width: radius * 2, height: radius * 2, layerIds: ["sites"] }) as any[];
    const ids = hits.map((hit) => String(hit.object?.properties?.niche_id)).filter((id) => id !== "undefined");
    if (!ids.length) return;
    setDeleteMarks((current) => {
      const changed = ids.some((id) => drag.unmark ? current.has(id) : !current.has(id));
      if (!changed) return current;
      const next = new Set(current);
      ids.forEach((id) => drag.unmark ? next.delete(id) : next.add(id));
      return next;
    });
  };

  const moveSitesBy = (
    ids: string[],
    origins: Record<string, [number, number]>,
    bases: Record<string, [number, number]>,
    dx: number,
    dy: number,
  ) => {
    const next = { ...positionDrafts };
    ids.forEach((id) => {
      const origin = origins[id];
      const base = bases[id];
      if (!origin || !base) return;
      const x = origin[0] + dx;
      const y = origin[1] + dy;
      if (Math.abs(x - base[0]) < 1e-6 && Math.abs(y - base[1]) < 1e-6) delete next[id];
      else next[id] = { x, y, baseX: base[0], baseY: base[1] };
    });
    pushPositionDrafts(next);
  };

  const dragOriginsFor = (ids: string[]) => {
    const origins: Record<string, [number, number]> = {};
    const bases: Record<string, [number, number]> = {};
    ids.forEach((id) => {
      const feature = siteById.get(id);
      if (!feature) return;
      const draft = positionDrafts[id];
      origins[id] = sitePosition(feature);
      bases[id] = draft ? [draft.baseX, draft.baseY] : feature.geometry.coordinates;
    });
    return { origins, bases };
  };

  const worldAt = (info: any): [number, number] | null => {
    const viewport = deckRef.current?.deck?.getViewports?.()[0];
    if (viewport && Number.isFinite(info?.x) && Number.isFinite(info?.y)) {
      const world = viewport.unproject([info.x, info.y]) as number[];
      return [world[0], world[1]];
    }
    return info?.coordinate ? [info.coordinate[0], info.coordinate[1]] : null;
  };

  const onSiteDragStart = (info: any, event?: any) => {
    if (eraseToolActive) {
      // One undo step per brush stroke.
      setPositionUndo((history) => [...history.slice(-49), currentEdits()]);
      setPositionRedo([]);
      setPositionMessage(null);
      eraseDrag.current = { unmark: Boolean(event?.srcEvent?.altKey) };
      const deltaX = Number(event?.deltaX) || 0;
      const deltaY = Number(event?.deltaY) || 0;
      eraseAt({ x: info.x - deltaX, y: info.y - deltaY });
      eraseAt(info);
      return true;
    }
    if (!moveToolActive || info?.layer?.id !== "sites" || !info.object || !sites) return;
    const id = String(info.object.properties.niche_id);
    // deck.gl reports dragstart only after the pan threshold is crossed, so
    // anchor the drag at the pointer-down location (current point minus the
    // gesture delta); otherwise the niche trails the cursor by that distance.
    const deltaX = Number(event?.deltaX) || 0;
    const deltaY = Number(event?.deltaY) || 0;
    const start = worldAt({ ...info, x: info.x - deltaX, y: info.y - deltaY });
    if (!start) return;
    // Dragging a selected niche moves the whole (loaded) selection; dragging
    // any other niche selects and moves only that niche.
    const ids = selection.has(id) ? [...selection].filter((item) => siteById.has(item)) : [id];
    if (!selection.has(id)) {
      onSelection([id], "replace");
    }
    onSelectedSite(id);
    const { origins, bases } = dragOriginsFor(ids);
    siteDrag.current = { ids: Object.keys(origins), start, origins, bases };
    setSiteDragDelta({ ids: Object.keys(origins), dx: 0, dy: 0 });
    setPositionMessage(null);
    return true;
  };

  const onSiteDrag = (info: any) => {
    if (eraseDrag.current) {
      eraseAt(info);
      return true;
    }
    const drag = siteDrag.current;
    if (!drag) return;
    const world = worldAt(info);
    if (!world) return true;
    setSiteDragDelta({ ids: drag.ids, dx: world[0] - drag.start[0], dy: world[1] - drag.start[1] });
    return true;
  };

  const onSiteDragEnd = (info: any) => {
    if (eraseDrag.current) {
      eraseAt(info);
      eraseDrag.current = null;
      return true;
    }
    const drag = siteDrag.current;
    if (!drag) return;
    siteDrag.current = null;
    const world = worldAt(info);
    const last = siteDragDelta;
    setSiteDragDelta(null);
    const dx = world ? world[0] - drag.start[0] : last?.dx ?? 0;
    const dy = world ? world[1] - drag.start[1] : last?.dy ?? 0;
    const unitsPerPixel = 1 / Math.pow(2, Number(viewState.zoom) || 0);
    if (Math.hypot(dx, dy) < unitsPerPixel * 0.75) return true;
    moveSitesBy(drag.ids, drag.origins, drag.bases, dx, dy);
    return true;
  };

  const nudgeSelectedSites = (screenDx: number, screenDy: number, stepUm: number) => {
    const viewport = deckRef.current?.deck?.getViewports?.()[0];
    const ids = [...selection].filter((id) => siteById.has(id));
    if (!ids.length) return;
    // Convert a screen direction into world axes so arrow keys follow the
    // visible orientation regardless of the view's Y convention.
    let dx = screenDx * stepUm;
    let dy = -screenDy * stepUm;
    if (viewport) {
      const origin = viewport.unproject([0, 0]) as number[];
      const probe = viewport.unproject([screenDx, screenDy]) as number[];
      const length = Math.hypot(probe[0] - origin[0], probe[1] - origin[1]) || 1;
      dx = ((probe[0] - origin[0]) / length) * stepUm;
      dy = ((probe[1] - origin[1]) / length) * stepUm;
    }
    const { origins, bases } = dragOriginsFor(ids);
    moveSitesBy(Object.keys(origins), origins, bases, dx, dy);
  };

  const undoPositions = () => {
    if (!positionUndo.length) return;
    setPositionRedo((history) => [...history, currentEdits()]);
    applyEdits(positionUndo[positionUndo.length - 1]);
    setPositionUndo((history) => history.slice(0, -1));
  };

  const redoPositions = () => {
    if (!positionRedo.length) return;
    setPositionUndo((history) => [...history, currentEdits()]);
    applyEdits(positionRedo[positionRedo.length - 1]);
    setPositionRedo((history) => history.slice(0, -1));
  };

  const discardPositions = () => {
    if (!pendingEditCount && !pendingPositionIds.length) return;
    pushEdit({ positions: {}, deletes: new Set(), restores: new Set() });
  };

  const savePositions = async () => {
    const entries = Object.entries(positionDrafts).filter(([id]) => !deleteMarks.has(id));
    const deleteIds = [...deleteMarks];
    const restoreIds = [...restoreMarks];
    if ((!entries.length && !deleteIds.length && !restoreIds.length) || readOnly) return;
    setPositionBusy(true);
    setPositionMessage(null);
    const parts: string[] = [];
    try {
      if (restoreIds.length) {
        const restored = await api.restoreSites(projectKey, restoreIds);
        setRestoreMarks(new Set());
        parts.push(`restored ${restored.restored}`);
      }
      if (entries.length) {
      const result = await api.updateSitePositions(
        projectKey,
        entries.map(([niche_id, draft]) => ({ niche_id, x: draft.x, y: draft.y })),
        "Manual placement in the Explore canvas",
      );
      // Patch the loaded collection so saved niches do not snap back while
      // the canonical positions are re-read from the store.
      setSites((current) => current ? {
        ...current,
        features: current.features.map((feature) => {
          const draft = positionDrafts[String(feature.properties.niche_id)];
          if (!draft) return feature;
          return {
            ...feature,
            geometry: { ...feature.geometry, coordinates: [draft.x, draft.y] as [number, number] },
            properties: {
              ...feature.properties,
              position_edited: 1,
              original_x_um: typeof feature.properties.original_x_um === "number" ? feature.properties.original_x_um : draft.baseX,
              original_y_um: typeof feature.properties.original_y_um === "number" ? feature.properties.original_y_um : draft.baseY,
            },
          };
        }),
      } : current);
      setPositionDrafts({});
      parts.push(`moved ${result.moved} (max shift ${formatNumber(result.max_shift_um)} µm)`);
      }
      if (deleteIds.length) {
        const deleted = await api.deleteSites(projectKey, deleteIds, "Deleted in the Explore canvas");
        const removed = new Set(deleted.niche_ids);
        setSites((current) => current ? {
          ...current,
          features: current.features.filter((feature) => !removed.has(String(feature.properties.niche_id))),
        } : current);
        onSelection(deleted.niche_ids, "subtract");
        if (selectedSite && removed.has(selectedSite)) onSelectedSite(null);
        setDeleteMarks(new Set());
        setPositionDrafts((current) => {
          const next = { ...current };
          removed.forEach((id) => delete next[id]);
          return next;
        });
        parts.push(`deleted ${deleted.deleted} (restorable)`);
      }
      setPositionUndo([]);
      setPositionRedo([]);
      setPositionMessage({ text: `Saved · ${parts.join(" · ")}`, error: false });
    } catch (cause) {
      setPositionMessage({ text: `${parts.length ? `Partly saved (${parts.join(", ")}). ` : ""}${String(cause)}`, error: true });
    } finally {
      setPositionBusy(false);
      if (parts.length) {
        setSitesRevision((value) => value + 1);
        onSitePositionsSaved();
      }
    }
  };

  const markSelectionForDeletion = () => {
    if (!selectedLoadedIds.length || readOnly) return;
    toggleDeleteMarks(selectedLoadedIds, "mark");
  };

  const restoreSelectedPositions = async () => {
    if (!selectedEditedIds.length || readOnly) return;
    setPositionBusy(true);
    setPositionMessage(null);
    try {
      const result = await api.resetSitePositions(projectKey, selectedEditedIds);
      setPositionDrafts((current) => {
        const next = { ...current };
        selectedEditedIds.forEach((id) => delete next[id]);
        return next;
      });
      setPositionMessage({ text: `Restored ${result.moved} acquisition position${result.moved === 1 ? "" : "s"}`, error: false });
      setSitesRevision((value) => value + 1);
      onSitePositionsSaved();
    } catch (cause) {
      setPositionMessage({ text: String(cause), error: true });
    } finally {
      setPositionBusy(false);
    }
  };

  useEffect(() => {
    if (!editingAllowed) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName) || target.isContentEditable)) return;
      if (event.key === "Escape" && siteDrag.current) {
        siteDrag.current = null;
        setSiteDragDelta(null);
        return;
      }
      if ((event.key === "Delete" || event.key === "Backspace") && !event.metaKey && !event.ctrlKey && selectedLoadedIds.length) {
        event.preventDefault();
        markSelectionForDeletion();
        return;
      }
      const editContext = moveToolActive || eraseToolActive || pendingEditCount > 0 || positionUndo.length > 0 || positionRedo.length > 0;
      if (editContext && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) redoPositions();
        else undoPositions();
        return;
      }
      const direction = event.key === "ArrowLeft" ? [-1, 0] : event.key === "ArrowRight" ? [1, 0]
        : event.key === "ArrowUp" ? [0, -1] : event.key === "ArrowDown" ? [0, 1] : null;
      if (!direction || !selection.size || !moveToolActive) return;
      event.preventDefault();
      nudgeSelectedSites(direction[0], direction[1], event.shiftKey ? 10 : 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const completeLandmarks = landmarks.filter((pair) => pair.imagePx && pair.siteUm);

  const restoreSavedLandmarks = async () => {
    setBusy(true); setMessage("");
    try {
      const saved = (await api.project(projectKey)).registration;
      const pairs = restoreLandmarkPairs(saved?.params?.image_landmarks_px, saved?.params?.site_landmarks_um);
      if (!pairs.length) { setMessage("No saved tissue landmarks"); return; }
      onLandmarks(pairs.map(pair => ({ imagePx: pair.source, siteUm: pair.target })));
      setMethod(saved?.method === "landmark_tps" ? "landmark_tps" : "landmark_affine");
    } catch (cause) { setMessage(String(cause)); }
    finally { setBusy(false); }
  };

  const applyRegistration = async () => {
    if (readOnly) return;
    setBusy(true);
    setMessage("");
    try {
      const metrics = await api.register(projectKey, {
        method,
        image_px: completeLandmarks.map((pair) => pair.imagePx!) as [number, number][],
        site_um: completeLandmarks.map((pair) => pair.siteUm!) as [number, number][],
      });
      setMessage(`RMS ${formatNumber(Number(metrics.rms_error ?? metrics.icp_mean_nn_um ?? 0))} µm`);
      onLandmarks([]);
      onCoordSystem("registered");
      await onRegistered();
    } catch (cause) {
      setMessage(String(cause));
    } finally {
      setBusy(false);
    }
  };

  const selectionMode = (event: React.PointerEvent): SelectionMode =>
    event.altKey ? "subtract" : event.shiftKey ? "add" : "replace";

  const localPoint = (event: React.PointerEvent): [number, number] => {
    const bounds = surfaceRef.current!.getBoundingClientRect();
    return [event.clientX - bounds.left, event.clientY - bounds.top];
  };

  const onPointerDown = (event: React.PointerEvent) => {
    if (registrationMode || !["rectangle", "lasso", "brush"].includes(tool)) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    const point = localPoint(event);
    setGesture({ points: [point], mode: selectionMode(event) });
  };

  const onPointerMove = (event: React.PointerEvent) => {
    if (!gesture) return;
    const point = localPoint(event);
    setGesture((current) => current ? { ...current, points: [...current.points, point] } : null);
  };

  const onPointerUp = (event: React.PointerEvent) => {
    if (!gesture) return;
    const points = [...gesture.points, localPoint(event)];
    applyScreenSelection(points, tool, gesture.mode);
    setGesture(null);
  };

  const applyScreenSelection = (points: Array<[number, number]>, activeTool: SelectionTool, mode: SelectionMode) => {
    const viewport = deckRef.current?.deck?.getViewports?.()[0];
    if (!viewport || !sites) return;
    const selected = sites.features.filter((feature) => {
      const projected = viewport.project(sitePosition(feature)) as [number, number];
      if (activeTool === "brush") return points.some((point) => distance(projected, point) <= 18);
      if (activeTool === "rectangle") {
        const start = points[0];
        const end = points.at(-1)!;
        return projected[0] >= Math.min(start[0], end[0]) && projected[0] <= Math.max(start[0], end[0])
          && projected[1] >= Math.min(start[1], end[1]) && projected[1] <= Math.max(start[1], end[1]);
      }
      return pointInPolygon(projected, points);
    }).map((feature) => String(feature.properties.niche_id));
    onSelection(selected, mode);
    if (selected.length === 1) onSelectedSite(selected[0]);
  };

  const onCanvasClick = (info: any) => {
    if (readOnly || busy || !registrationMode || tissueManualMode || !image || landmarkGesture.ignoreClick() || ["sites", "qi-rois"].includes(info.layer?.id) || !info.coordinate) return;
    const position: [number, number] = [info.coordinate[0], info.coordinate[1]];
    const imagePx = umToPx(position, image.meta, flipY);
    const next = [...landmarks];
    const open = next.findIndex((pair) => pair.imagePx === null && pair.siteUm !== null);
    if (open >= 0) next[open] = { ...next[open], imagePx };
    else next.push({ imagePx, siteUm: null });
    onLandmarks(next);
  };

  const manualAdjustmentLayer = tissueManualMode && image ? {
    name: "Tissue image",
    width: image.meta.full_width,
    height: image.meta.full_height,
  } : microscopyAdjustmentLayer;
  const manualDraftAffine = tissueManualMode ? tissueDraftAffine : microscopyDraftAffine;
  const manualOriginalAffine = tissueManualMode
    ? tissueAdjustOriginalAffine.current
    : microscopyAdjustOriginalAffine.current;

  const microscopyWorldPoint = (event: React.PointerEvent): [number, number] | null => {
    const viewport = deckRef.current?.deck?.getViewports?.()[0];
    if (!viewport) return null;
    const world = viewport.unproject(localPoint(event)) as number[];
    return [world[0], world[1]];
  };

  const onMicroscopyPointerDown = (event: React.PointerEvent) => {
    if (!manualAdjustmentLayer || !manualDraftAffine) return;
    const world = microscopyWorldPoint(event);
    if (!world || !pointInAffineImage(world, manualDraftAffine, manualAdjustmentLayer.width, manualAdjustmentLayer.height)) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    microscopyDrag.current = { mode: "move", start: world, affine: cloneAffine(manualDraftAffine) };
    setMicroscopyDragging(true);
    setMicroscopyResizeCorner(null);
    setMicroscopyAdjustMessage("");
  };

  const onMicroscopyResizePointerDown = (event: React.PointerEvent, corner: number) => {
    if (!manualDraftAffine) return;
    const world = microscopyWorldPoint(event);
    if (!world) return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    microscopyDrag.current = { mode: "resize", corner, start: world, affine: cloneAffine(manualDraftAffine) };
    setMicroscopyDragging(true);
    setMicroscopyResizeCorner(corner);
    setMicroscopyAdjustMessage("");
  };

  const onMicroscopyPointerMove = (event: React.PointerEvent) => {
    if (!microscopyDrag.current) return;
    const world = microscopyWorldPoint(event);
    if (!world) return;
    const interaction = microscopyDrag.current;
    let next = cloneAffine(interaction.affine);
    if (interaction.mode === "resize" && manualAdjustmentLayer) {
      const sourceCorner = imageSourceCorners(manualAdjustmentLayer.width, manualAdjustmentLayer.height)[interaction.corner];
      const cornerWorld = affinePoint(interaction.affine, sourceCorner);
      const draggedWorld: [number, number] = [
        cornerWorld[0] + world[0] - interaction.start[0],
        cornerWorld[1] + world[1] - interaction.start[1],
      ];
      next = resizeAffineFromCorner(
        interaction.affine,
        manualAdjustmentLayer.width,
        manualAdjustmentLayer.height,
        interaction.corner,
        draggedWorld,
        event.shiftKey,
      );
    }
    if (interaction.mode === "move") {
      next[0][2] += world[0] - interaction.start[0];
      next[1][2] += world[1] - interaction.start[1];
    }
    if (tissueManualMode) setTissueDraftAffine(next);
    else setMicroscopyDraftAffine(next);
  };

  const endMicroscopyDrag = () => {
    microscopyDrag.current = null;
    setMicroscopyDragging(false);
    setMicroscopyResizeCorner(null);
  };

  const nudgeMicroscopy = (dx: number, dy: number) => {
    const update = (current: number[][] | null) => {
      if (!current) return current;
      const next = cloneAffine(current);
      next[0][2] += dx;
      next[1][2] += dy;
      return next;
    };
    if (tissueManualMode) setTissueDraftAffine(update);
    else setMicroscopyDraftAffine(update);
  };

  const saveMicroscopyAdjustment = async () => {
    if (!manualDraftAffine || !manualAdjustmentLayer || readOnly) return;
    setBusy(true);
    setMicroscopyAdjustMessage("");
    try {
      if (tissueManualMode) {
        const imagePx: [number, number][] = [
          [0, 0],
          [manualAdjustmentLayer.width, 0],
          [0, manualAdjustmentLayer.height],
        ];
        await api.register(projectKey, {
          method: "landmark_affine",
          image_px: imagePx,
          site_um: imagePx.map((point) => affinePoint(manualDraftAffine, point)),
        });
        // Preserve the saved placement while the canonical metadata reloads.
        // Otherwise leaving adjustment mode exposes the pre-save ImageMeta,
        // which makes a successful registration appear to snap back.
        setImage((current) => current ? {
          ...current,
          meta: {
            ...current.meta,
            affine: cloneAffine(manualDraftAffine),
            coordinate_system: "registered",
            bounds_um: affineBounds(
              manualDraftAffine,
              manualAdjustmentLayer.width,
              manualAdjustmentLayer.height,
            ),
          },
        } : current);
        onLandmarks([]);
        onCoordSystem("registered");
        await onRegistered();
        setRegistrationMode(false);
      } else if (microscopyAdjustmentId) {
        await api.registerMicroscopy(projectKey, microscopyAdjustmentId, {
          method: "manual",
          affine: manualDraftAffine,
          target_kind: "mechanomics",
        });
        onMicroscopyAdjustment(null);
        onMicroscopyAdjusted();
      }
    } catch (cause) {
      setMicroscopyAdjustMessage(String(cause));
    } finally {
      setBusy(false);
    }
  };

  const startAutomaticRegistration = async () => {
    if (!microscopyAdjustmentId || !microscopyAdjustmentLayer?.registered || readOnly) return;
    setAutoBusy(true);
    setAutoCandidate(null);
    setAutoVariant("current");
    setAutoProgress(0);
    setAutoProgressMessage("Preparing automatic BF–microscopy registration");
    setMicroscopyAdjustMessage("");
    try {
      const started = await api.autoRegisterMicroscopy(projectKey, microscopyAdjustmentId);
      setAutoJobId(started.job_id);
      for (;;) {
        const status = await api.job(projectKey, started.job_id);
        const progress = Number(status.metrics.progress);
        if (Number.isFinite(progress)) setAutoProgress(Math.max(0, Math.min(1, progress)));
        if (typeof status.metrics.message === "string") setAutoProgressMessage(status.metrics.message);
        if (status.status === "done") {
          const candidate = status.metrics.candidate as AutoRegistrationCandidate | undefined;
          if (!candidate?.candidate_id) throw new Error("Automatic registration finished without a preview candidate");
          setAutoCandidate(candidate);
          setAutoVariant(candidate.recommended_variant);
          setAutoProgress(1);
          setAutoProgressMessage(candidate.outcome === "no_change"
            ? "Current alignment retained — no safe adjustment was necessary"
            : "Candidate ready — compare it with the current alignment before applying");
          break;
        }
        if (status.status === "failed") {
          throw new Error((status.error ?? "Automatic registration failed").split("\n")[0]);
        }
        if (status.status === "cancelled") {
          setAutoProgressMessage("Automatic registration cancelled");
          break;
        }
        await new Promise((resolve) => window.setTimeout(resolve, 450));
      }
    } catch (cause) {
      setMicroscopyAdjustMessage(String(cause));
    } finally {
      setAutoBusy(false);
      setAutoJobId(null);
    }
  };

  const cancelAutomaticRegistration = async () => {
    if (!autoJobId) return;
    await api.cancelJob(projectKey, autoJobId).catch(() => undefined);
    setAutoProgressMessage("Cancellation requested…");
  };

  const discardAutomaticRegistration = () => {
    setAutoCandidate(null);
    setAutoVariant("current");
    setAutoProgress(0);
    setAutoProgressMessage("");
    setMicroscopyAdjustMessage("");
  };

  const applyAutomaticRegistration = async () => {
    if (!autoCandidate || !microscopyAdjustmentId || autoVariant === "current") return;
    setAutoBusy(true);
    setMicroscopyAdjustMessage("");
    try {
      await api.applyAutoRegistration(
        projectKey,
        microscopyAdjustmentId,
        autoCandidate.candidate_id,
        autoVariant,
      );
      discardAutomaticRegistration();
      onMicroscopyAdjustment(null);
      await onMicroscopyAdjusted();
    } catch (cause) {
      setMicroscopyAdjustMessage(String(cause));
    } finally {
      setAutoBusy(false);
    }
  };

  const resetMicroscopyAdjustment = () => {
    endMicroscopyDrag();
    if (manualOriginalAffine) {
      if (tissueManualMode) setTissueDraftAffine(cloneAffine(manualOriginalAffine));
      else setMicroscopyDraftAffine(cloneAffine(manualOriginalAffine));
    }
    setMicroscopyAdjustMessage("");
  };

  const adjustmentDelta = manualDraftAffine && manualOriginalAffine ? [
    manualDraftAffine[0][2] - manualOriginalAffine[0][2],
    manualDraftAffine[1][2] - manualOriginalAffine[1][2],
  ] : [0, 0];
  const adjustmentScale = manualDraftAffine && manualOriginalAffine
    ? affineScaleRatios(manualDraftAffine, manualOriginalAffine)
    : [1, 1];
  const microscopyAdjustmentScreenCorners = (() => {
    if (!manualAdjustmentLayer || !manualDraftAffine) return null;
    const viewport = deckRef.current?.deck?.getViewports?.()[0];
    if (!viewport) return null;
    return affineImageCorners(
      manualDraftAffine,
      manualAdjustmentLayer.width,
      manualAdjustmentLayer.height,
    ).map((point) => {
      const projected = viewport.project(point) as number[];
      return [projected[0], projected[1]] as [number, number];
    });
  })();
  const adjustableMicroscopyLayers = microscopyLayers.filter((layer) => !layer.offline && !layer.source_changed);
  const canvasChannels = activeScanCollection
    ? [...new Set([...activeScanCollection.channels, ...activeScanCollection.dynamic_channels])]
    : sites?.channels ?? [];
  const registrationOpen = registrationMode || Boolean(microscopyAdjustmentId);
  const positionBarOpen = !registrationOpen && (tool === "move" || tool === "erase" || pendingEditCount > 0);
  const pendingSummary = [
    pendingMoveCount ? `${pendingMoveCount.toLocaleString()} moved · max shift ${formatNumber(pendingMaxShift)} µm` : "",
    pendingDeleteCount ? `${pendingDeleteCount.toLocaleString()} to delete` : "",
    pendingRestoreCount ? `${pendingRestoreCount.toLocaleString()} to restore` : "",
  ].filter(Boolean).join(" · ");
  const autoPreviewMetrics = autoCandidate && autoVariant !== "current"
    ? (autoVariant === "affine" ? autoCandidate.variants.affine : autoCandidate.variants.deformable)?.metrics
    : autoCandidate?.baseline_metrics;
  const autoNoChange = autoCandidate?.outcome === "no_change" || autoCandidate?.recommended_variant === "current";
  const selectRegistrationTarget = (value: string) => {
    if (value === "tissue") {
      if (microscopyAdjustmentId) setMethod("manual_affine");
      onMicroscopyAdjustment(null);
      setRegistrationMode(true);
      return;
    }
    setRegistrationMode(false);
    onMicroscopyAdjustment(value);
  };
  const cancelManualAdjustment = () => {
    endMicroscopyDrag();
    if (tissueManualMode) setRegistrationMode(false);
    else onMicroscopyAdjustment(null);
    setMicroscopyAdjustMessage("");
  };

  const landmarkViewport = useMemo(() => new OrthographicViewport({
    ...viewState,
    width: surfaceSize.width,
    height: surfaceSize.height,
  }), [viewState, surfaceSize]);
  const landmarkSpan: [number, number] = landmarkViewport ? (() => {
    const start = landmarkViewport.unproject([0, 0]);
    const end = landmarkViewport.unproject([surfaceSize.width, surfaceSize.height]);
    return [end[0] - start[0], end[1] - start[1]];
  })() : [0, 0];
  const editLandmark = (index: number, kind: "image" | "site", point: [number, number]) => {
    if (readOnly || busy || !image) return;
    onLandmarks(landmarks.map((pair, i) => i !== index ? pair : kind === "image"
      ? { ...pair, imagePx: umToPx(point, image.meta, flipY) }
      : { imagePx: pair.imagePx, siteUm: point }));
    setMessage("");
  };

  return (
    <div className={`spatial-workspace ${registrationMode || microscopyAdjustmentId ? "with-registration" : ""} ${positionBarOpen ? "with-position-edit" : ""}`}>
      <div className="view-toolbar">
        <div className="tool-segment" role="toolbar" aria-label="Selection tools">
          <ToolButton label="Pan" active={tool === "pan"} onClick={() => onTool("pan")}><Hand /></ToolButton>
          <ToolButton label="Select" active={tool === "click"} onClick={() => onTool("click")}><MousePointer2 /></ToolButton>
          <ToolButton label="Rectangle select" active={tool === "rectangle"} onClick={() => onTool("rectangle")}><BoxSelect /></ToolButton>
          <ToolButton label="Lasso select" active={tool === "lasso"} onClick={() => onTool("lasso")}><LassoSelect /></ToolButton>
          <ToolButton label="Brush select" active={tool === "brush"} onClick={() => onTool("brush")}><Brush /></ToolButton>
          <ToolButton label={readOnly ? "Move niches (read-only project)" : "Move niches"} active={tool === "move"} disabled={readOnly} onClick={() => onTool("move")}><Move /></ToolButton>
          <ToolButton label={readOnly ? "Delete niches (read-only project)" : "Delete niches"} active={tool === "erase"} disabled={readOnly} onClick={() => onTool("erase")}><Eraser /></ToolButton>
        </div>
        <span className="toolbar-divider" />
        <button className="compact-control" onClick={() => setViewState(fittedViewState)}><Focus /> Fit</button>
        {annotations.toolbar}
        <select value={coordSystem} onChange={(event) => onCoordSystem(event.target.value as CoordinateSystem)} aria-label="Coordinate system">
          <option value="stage_um">Stage coordinates</option>
          <option value="registered" disabled={!registered}>Registered</option>
        </select>
        <select value={channel} onChange={(event) => onChannel(event.target.value)} aria-label="Mechanical channel">
          {canvasChannels.map((name) => <option key={name} value={name}>{scanCatalog.channel_specs.find(item => item.quantity === name)?.label ?? readable(name)}</option>)}
        </select>
        <span className="toolbar-spacer" />
        <button className={`compact-control ${registrationOpen ? "active" : ""}`} disabled={readOnly} onClick={() => {
          if (registrationOpen) {
            endMicroscopyDrag();
            setRegistrationMode(false);
            onMicroscopyAdjustment(null);
          } else {
            setRegistrationMode(true);
          }
        }}>
          <LocateFixed /> Register
        </button>
      </div>

      {registrationMode && !tissueManualMode && (
        <div className="registration-bar">
          <ScanSearch />
          <strong>Register</strong>
          <label className="registration-target"><span>Layer</span><select aria-label="Registration layer" value="tissue" onChange={(event) => selectRegistrationTarget(event.target.value)}>
            <option value="tissue">Tissue image</option>
            {adjustableMicroscopyLayers.map((layer) => <option value={layer.id} key={layer.id}>{layer.name}</option>)}
          </select></label>
          <select aria-label="Tissue registration method" disabled={busy} value={method} onChange={(event) => {
            setMethod(event.target.value);
            if (event.target.value === "manual_affine") onLandmarks([]);
          }}>
            <option value="manual_affine">Manual affine</option>
            <option value="landmark_affine">Affine</option>
            <option value="landmark_tps">Thin-plate spline</option>
          </select>
          <span>{completeLandmarks.length} paired</span>
          <button className="button primary compact" disabled={readOnly || completeLandmarks.length < 3 || busy} onClick={applyRegistration}>Apply</button>
          <button className="button quiet compact" disabled={busy} onClick={() => onLandmarks([])}>Clear</button>
          <button className="button quiet compact" disabled={busy || !registered || Boolean(landmarks.length)} title="Restore saved tissue registration landmarks" onClick={restoreSavedLandmarks}><RotateCcw />Restore landmarks</button>
          {message && <span className="registration-message">{message}</span>}
        </div>
      )}

      {microscopyAdjustmentId && (autoBusy || autoCandidate) && (
        <div className="registration-bar microscopy-auto-registration-bar">
          <ScanSearch />
          <strong>Automatic — BF to microscopy</strong>
          {autoCandidate ? <>
            <div className="registration-variant-segment" role="group" aria-label="Automatic registration preview">
              <button className={autoVariant === "current" ? "active" : ""} onClick={() => setAutoVariant("current")}>Current</button>
              {autoCandidate.variants.affine && <button className={autoVariant === "affine" ? "active" : ""} onClick={() => setAutoVariant("affine")}>Affine</button>}
              {autoCandidate.variants.deformable && <button className={autoVariant === "deformable" ? "active" : ""} onClick={() => setAutoVariant("deformable")}>Deformable</button>}
            </div>
            {!autoNoChange && <label className="auto-opacity"><span>Opacity</span><input type="range" min="0.1" max="1" step="0.05" value={autoPreviewOpacity} onChange={(event) => setAutoPreviewOpacity(Number(event.target.value))} /></label>}
            {autoPreviewMetrics && <span className="auto-registration-metrics">MI {formatMetric(autoPreviewMetrics.normalized_mutual_information)} · Dice {formatMetric(autoPreviewMetrics.tissue_dice)} · Edge {formatMetric(autoPreviewMetrics.symmetric_edge_distance_px)} px</span>}
            <span className="toolbar-spacer" />
            <button className="button quiet compact" disabled={autoBusy} onClick={discardAutomaticRegistration}>{autoNoChange ? "Close" : "Discard"}</button>
            {!autoNoChange && <button className="button primary compact" disabled={autoBusy || autoVariant === "current"} onClick={applyAutomaticRegistration}>{autoBusy ? "Applying…" : autoVariant === "affine" ? "Keep affine only" : "Apply deformable"}</button>}
          </> : <>
            <progress max={1} value={autoProgress} aria-label="Automatic registration progress" />
            <span>{autoProgressMessage || "Registering…"}</span>
            <span className="toolbar-spacer" />
            <button className="button quiet compact" disabled={!autoJobId} onClick={cancelAutomaticRegistration}>Cancel</button>
          </>}
          {autoCandidate?.warnings.map((warning) => <span className="registration-message" title={warning} key={warning}>{warning}</span>)}
          {microscopyAdjustMessage && <span className="registration-message error">{microscopyAdjustMessage}</span>}
        </div>
      )}

      {manualAdjustmentLayer && manualDraftAffine && (tissueManualMode || microscopyAdjustmentId) && !autoCandidate && !autoBusy && (
        <div className="registration-bar microscopy-adjustment-bar">
          <Move />
          <strong>Manual affine</strong>
          <label className="registration-target"><span>Layer</span><select aria-label="Registration layer" value={tissueManualMode ? "tissue" : microscopyAdjustmentId ?? "tissue"} onChange={(event) => selectRegistrationTarget(event.target.value)}>
            <option value="tissue">Tissue image</option>
            {adjustableMicroscopyLayers.map((layer) => <option value={layer.id} key={layer.id}>{layer.name}</option>)}
          </select></label>
          {tissueManualMode && <select aria-label="Tissue registration method" value={method} onChange={(event) => setMethod(event.target.value)}>
            <option value="manual_affine">Manual affine</option>
            <option value="landmark_affine">Landmark affine</option>
            <option value="landmark_tps">Thin-plate spline</option>
          </select>}
          <span>Drag to move · drag corners to resize (Shift locks aspect)</span>
          {!tissueManualMode && microscopyAdjustmentLayer?.registration?.method === "tps" && <span className="registration-message error">Saving replaces TPS with this manual affine.</span>}
          {!tissueManualMode && <button className="button secondary compact" disabled={!microscopyAdjustmentLayer?.registered || busy} onClick={startAutomaticRegistration} title={microscopyAdjustmentLayer?.registered ? "Refine this coarse alignment against the BF tissue image" : "Create a coarse manual alignment first"}><ScanSearch /> Auto align</button>}
          <span className="toolbar-spacer" />
          <span>Δx {formatSigned(adjustmentDelta[0])} µm · Δy {formatSigned(adjustmentDelta[1])} µm · Size {formatPercent(adjustmentScale[0])} × {formatPercent(adjustmentScale[1])}</span>
          <button className="button quiet compact" disabled={busy} onClick={resetMicroscopyAdjustment}>Reset</button>
          <button className="button quiet compact" disabled={busy} onClick={cancelManualAdjustment}>Cancel</button>
          <button className="button primary compact" disabled={busy || readOnly} onClick={saveMicroscopyAdjustment}>{busy ? "Saving…" : "Save transform"}</button>
          {microscopyAdjustMessage && <span className="registration-message error">{microscopyAdjustMessage}</span>}
        </div>
      )}

      {positionBarOpen && (
        <div className="registration-bar niche-position-bar" role="toolbar" aria-label="Niche placement">
          {tool === "erase" ? <Eraser /> : <Move />}
          <strong>{tool === "erase" ? "Delete niches" : tool === "move" ? "Move niches" : "Edit niches"}</strong>
          <span className="niche-position-hint">{readOnly
            ? "Read-only project — edits cannot be saved"
            : tool === "erase"
              ? "Click or brush over niches to mark them · Alt unmarks · ⌫ marks the selection · click a red ghost to restore it"
              : tool === "move"
                ? "Drag a niche · drag a selected niche to move the selection · arrows nudge 1 µm (Shift 10 µm) · ⌫ deletes the selection · ⌘Z undo"
                : "Unsaved niche edits"}</span>
          <span className="toolbar-spacer" />
          {pendingSummary && <span className="niche-position-stats">{pendingSummary}</span>}
          <button className="button quiet compact icon-only" title="Undo (⌘Z)" aria-label="Undo placement" disabled={!positionUndo.length || positionBusy} onClick={undoPositions}><Undo2 /></button>
          <button className="button quiet compact icon-only" title="Redo (⇧⌘Z)" aria-label="Redo placement" disabled={!positionRedo.length || positionBusy} onClick={redoPositions}><Redo2 /></button>
          {tool !== "erase" && <button className="button quiet compact" disabled={positionBusy || readOnly || !selectedEditedIds.length} title="Return the selected niches to their acquisition coordinates" onClick={restoreSelectedPositions}>Restore positions{selectedEditedIds.length ? ` (${selectedEditedIds.length})` : ""}</button>}
          <button className="button quiet compact" disabled={positionBusy || readOnly || !selectedLoadedIds.length} title="Mark the selected niches for deletion (⌫)" onClick={markSelectionForDeletion}>Delete selected{selectedLoadedIds.length ? ` (${selectedLoadedIds.length.toLocaleString()})` : ""}</button>
          {tool === "erase" && visibleDeletedNiches.length > 0 && <button className="button quiet compact" disabled={positionBusy || readOnly} title="Mark every deleted niche shown as a ghost for restoration" onClick={() => pushEdit({ restores: new Set(visibleDeletedNiches.map((item) => item.niche_id)) })}>Restore all deleted ({visibleDeletedNiches.length.toLocaleString()})</button>}
          <button className="button quiet compact" disabled={positionBusy || !pendingEditCount} onClick={discardPositions}>Discard</button>
          <button className={`button compact ${pendingDeleteCount ? "danger-save" : "primary"}`} disabled={positionBusy || readOnly || !pendingEditCount} onClick={savePositions}>{positionBusy ? "Saving…" : pendingDeleteCount ? `Save · delete ${pendingDeleteCount.toLocaleString()}` : "Save changes"}</button>
        </div>
      )}

      <div className="deck-surface" ref={surfaceRef} onPointerDownCapture={landmarkGesture.onPointerDownCapture}>
        <DeckGL
          ref={deckRef}
          views={new OrthographicView({ id: "ortho" })}
          viewState={viewState}
          onViewStateChange={({ viewState: nextViewState }) => setViewState(nextViewState)}
          controller={{ dragPan: tool === "pan" && !annotations.drawing && !registrationMode && (!microscopyAdjustmentId || autoBusy || Boolean(autoCandidate)), scrollZoom: !annotations.drawing, doubleClickZoom: !annotations.active }}
          layers={[...layers, ...positionEditLayers, ...annotations.layers]}
          onClick={info => { if (!annotations.active) onCanvasClick(info); }}
          onDragStart={onSiteDragStart}
          onDrag={onSiteDrag}
          onDragEnd={onSiteDragEnd}
          pickingRadius={moveToolActive || eraseToolActive ? 4 : 0}
          getCursor={({ isDragging, isHovering }: { isDragging: boolean; isHovering: boolean }) => microscopyAdjustmentId && !autoBusy && !autoCandidate
            ? "move"
            : eraseToolActive
              ? isHovering ? "pointer" : "crosshair"
            : moveToolActive
              ? siteDragDelta || isDragging ? "grabbing" : isHovering ? "grab" : "default"
              : registrationMode || tool !== "pan" ? "crosshair" : "grab"}
          getTooltip={({ object, layer }: any) => {
            if (!object) return null;
            if (layer?.id?.startsWith("annotation-")) return { text: `${object.name ?? ""}${object.note ? `\n${object.note}` : ""}` };
            if (typeof layer?.id === "string" && layer.id.startsWith("st-overlay-")) return {
              html: `<strong>${escapeHtml(String(object.barcode))}</strong><br/>${object.total_intensity !== undefined ? `MSI spot · ${Number(object.total_intensity).toLocaleString()} total intensity` : `ST spot · ${Number(object.total_counts ?? 0).toLocaleString()} counts`}`,
            };
            if (layer?.id === "qi-rois") return {
              html: `<strong>${escapeHtml(String(object.label))} QI</strong><br/>${escapeHtml(String(object.timestamp))}`,
            };
            if (typeof layer?.id === "string" && layer.id.startsWith("qi-image-")) {
              const roi = qiRois?.rois.find((item) => `qi-image-${item.id}` === layer.id);
              return roi ? { html: `<strong>${escapeHtml(roi.label)} QI</strong><br/>${escapeHtml(roi.timestamp.replace("T", " "))}<br/>${escapeHtml(qiImages?.channelLabel ?? "")}` } : null;
            }
            if (layer?.id === "deleted-ghosts") return {
              html: `<strong>${escapeHtml(String(object.niche_id))}</strong><br/><em>${restoreMarks.has(object.niche_id) ? "Will be restored · click to cancel" : "Deleted · click to restore"}</em>`,
            };
            if (layer?.id === "scan-footprints") return {
              html: `<strong>${escapeHtml(readable(String(object.method)))} scan</strong><br/>${escapeHtml(String(object.timestamp))}<br/>${Number(object.grid?.x ?? 0)} × ${Number(object.grid?.y ?? 0)} pixels`,
            };
            if (!object.properties) return null;
            const niche = String(object.properties.niche_id);
            const placement = deleteMarks.has(niche) ? "<br/><em>Marked for deletion</em>" : positionDrafts[niche] ? "<br/><em>Moved · unsaved</em>" : object.properties.position_edited ? "<br/><em>Manually placed</em>" : "";
            return {
              html: `<strong>${escapeHtml(niche)}</strong><br/>${escapeHtml(sites?.feature_context?.label ?? readable(channel))}: ${formatNumber(object.properties[channel])} ${escapeHtml(sites?.feature_context?.unit ?? "")}<br/>${escapeHtml(String(object.properties.mechanical_quality ?? ""))}${placement}`,
            };
          }}
        />
        {annotations.overlay}
        {annotations.panel}
        {registrationMode && !tissueManualMode && image && landmarkViewport && <div className="landmark-edit-overlay" role="group" aria-label="Tissue registration landmarks">
          {landmarks.flatMap((pair, index) => (["image", "site"] as const).flatMap(kind => {
            const point = kind === "image" ? pair.imagePx && pxToUm(pair.imagePx, image.meta, flipY) : pair.siteUm;
            if (!point) return [];
            const screen = landmarkViewport.project(point);
            return [<LandmarkHandle key={`${index}-${kind}`} mode="html" positionUnit="px" position={[screen[0], screen[1]]} point={point} span={landmarkSpan} number={index + 1} label={`${kind === "image" ? "Image" : "Niche"} landmark ${index + 1}`} disabled={readOnly || busy} onChange={next => editLandmark(index, kind, next)} />];
          }))}
        </div>}
        {sites?.feature_context && valueRange && showScans && <div className="parameter-map-legend" role="status"><strong>{sites.feature_context.label} ({sites.feature_context.unit})</strong><span>{[sites.feature_context.model.replaceAll("_", " "), sites.feature_context.control_mode.replaceAll("_", " "), sites.feature_context.frequency_hz === null ? "" : `${sites.feature_context.frequency_hz} Hz`].filter(Boolean).join(" · ")}</span><div className="parameter-colorbar" /><small>{formatNumber(scale === "log" ? 10 ** valueRange.low : valueRange.low)} - {formatNumber(scale === "log" ? 10 ** valueRange.high : valueRange.high)} · {scale} · collection P{clip[0]}-P{clip[1]}</small><small>Outlined: review / not assessed · Gray: missing{scale === "log" ? ` / non-positive (${sites.value_range?.nonpositive ?? 0})` : ""}</small></div>}
        {positionMessage && !registrationOpen && (
          <div className={`niche-edit-toast ${positionMessage.error ? "error" : ""}`} role="status">
            <span>{positionMessage.text}</span>
            <button type="button" aria-label="Dismiss" onClick={() => setPositionMessage(null)}>×</button>
          </div>
        )}
        {qiImagesOn && qiImages && (
          <div className={`qi-canvas-legend ${interpolationOverlay ? "stacked" : ""}`} role="status">
            <strong>QI · {qiImages.channelLabel}</strong>
            <span className={`qi-colorbar ${qiImages.palette}`} />
            {qiImages.range
              ? <small>{formatNumber(qiImages.range.value_min)} – {formatNumber(qiImages.range.value_max)} {qiImages.unit}{qiImages.log ? " · log" : ""} · shared P2–P98 of {qiImages.range.n_rois} maps</small>
              : <small>Per-map contrast (P2–P98 of each map){qiImages.unit ? ` · ${qiImages.unit}` : ""}{qiImages.log ? " · log" : ""}</small>}
          </div>
        )}
        {interpolationOverlay && <div className="interpolation-legend" role="status"><strong>{interpolationOverlay.meta.name}</strong><span className={`interpolation-gradient ${interpolationOverlay.meta.palette}`} /><small>{formatNumber(interpolationOverlay.meta.value_min)}–{formatNumber(interpolationOverlay.meta.value_max)} {interpolationOverlay.meta.unit}</small><small>{readable(interpolationOverlay.meta.method)} · {interpolationOverlay.meta.pixel_size_um.toLocaleString()} µm</small></div>}
        {manualAdjustmentLayer && manualDraftAffine && (tissueManualMode || microscopyAdjustmentId) && !autoCandidate && !autoBusy && (
          <div
            className={`microscopy-adjust-overlay ${microscopyDragging ? "dragging" : ""} ${microscopyResizeCorner === null ? "" : `resizing resize-${microscopyResizeCorner}`}`}
            role="application"
            aria-label={`Adjust ${manualAdjustmentLayer.name} position and size`}
            tabIndex={0}
            onPointerDown={onMicroscopyPointerDown}
            onPointerMove={onMicroscopyPointerMove}
            onPointerUp={endMicroscopyDrag}
            onPointerCancel={endMicroscopyDrag}
            onKeyDown={(event) => {
              const step = event.shiftKey ? 10 : 1;
              const delta = event.key === "ArrowLeft" ? [-step, 0] : event.key === "ArrowRight" ? [step, 0] : event.key === "ArrowUp" ? [0, step] : event.key === "ArrowDown" ? [0, -step] : null;
              if (!delta) return;
              event.preventDefault();
              nudgeMicroscopy(delta[0], delta[1]);
            }}
          >
            {microscopyAdjustmentScreenCorners && (
              <>
                <svg className="microscopy-resize-outline" aria-hidden="true">
                  <polygon points={microscopyAdjustmentScreenCorners.map((point) => point.join(",")).join(" ")} />
                </svg>
                {microscopyAdjustmentScreenCorners.map((point, index) => (
                  <button
                    type="button"
                    className={`microscopy-resize-handle corner-${index}`}
                    aria-label={`Resize ${manualAdjustmentLayer.name} from ${["top left", "top right", "bottom right", "bottom left"][index]} corner`}
                    title="Drag to resize; hold Shift to preserve aspect ratio"
                    key={index}
                    style={{ left: point[0], top: point[1] }}
                    onPointerDown={(event) => onMicroscopyResizePointerDown(event, index)}
                  />
                ))}
              </>
            )}
          </div>
        )}
        {tool !== "pan" && tool !== "click" && tool !== "move" && tool !== "erase" && !registrationMode && !microscopyAdjustmentId && (
          <svg
            className="gesture-overlay"
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={() => setGesture(null)}
          >
            {gesture && tool === "rectangle" && <rect {...rectangleAttributes(gesture.points)} />}
            {gesture && tool === "lasso" && <polyline points={gesture.points.map((point) => point.join(",")).join(" ")} />}
            {gesture && tool === "brush" && <circle cx={gesture.points.at(-1)?.[0]} cy={gesture.points.at(-1)?.[1]} r="18" />}
          </svg>
        )}
      </div>

      <footer className="view-statusbar">
        <span>{activeScanCollection ? `${activeScanCollection.n_pixels.toLocaleString()} pixels` : `${sites?.features.length.toLocaleString() ?? 0} niches`}</span>
        {activeScanCollection?.method === "qi" && <span>{activeQiScanImages.length.toLocaleString()} image overlays</span>}
        {activeScanCollection?.method !== "qi" && activeScanCollection && sites?.truncated && <span>{sites.features.length.toLocaleString()} overview sample</span>}
        {activeScanCollection?.method !== "qi" && activeScanCollection && sites && !sites.truncated && sites.features.length < activeScanCollection.n_pixels && <span>{sites.features.length.toLocaleString()} visible</span>}
        {scanCatalog.collections.length > 0 && <span>{scanCatalog.acquisitions.filter((item) => item.collection_id === activeCollectionId).length} scans</span>}
        {Boolean(qiRois?.rois.length) && <span>{qiRois!.rois.length.toLocaleString()} QI maps{qiImagesOn ? " shown" : ""}</span>}
        <span>{selection.size.toLocaleString()} selected</span>
        {(["spatial_transcriptomics", "spatial_metabolomics"] as const).map(kind => {const count = spatialSpotOverlays.filter(overlay => overlay.layer.modality === kind).reduce((sum, overlay) => sum + overlay.spots.length, 0); return count > 0 && <span key={kind}>{count.toLocaleString()} {kind === "spatial_metabolomics" ? "MSI" : "ST"} spots overlaid</span>;})}
        {pendingEditCount > 0 && <span className="status-pending">{pendingEditCount.toLocaleString()} unsaved edit{pendingEditCount === 1 ? "" : "s"}</span>}
        {visibleDeletedNiches.length > 0 && <span>{visibleDeletedNiches.length.toLocaleString()} deleted</span>}
        <span>{scale === "log" ? "Log10" : "Linear"} · P{clip[0]}–P{clip[1]}</span>
        <span className="status-spacer" />
        <label><input type="checkbox" checked={flipY} onChange={(event) => setFlipY(event.target.checked)} /> Flip image Y</label>
      </footer>
    </div>
  );
}

function qiColor(label: string, selected: boolean): [number, number, number, number] {
  if (selected) return [255, 255, 255, 255];
  if (label === "Core") return [213, 94, 0, 235];
  if (label === "Margin") return [0, 158, 115, 235];
  return [86, 180, 233, 225];
}

function ToolButton({ label, active, onClick, children, disabled = false }: {
  label: string;
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  disabled?: boolean;
}) {
  return <button className={active ? "active" : ""} title={label} aria-label={label} aria-pressed={active} disabled={disabled} onClick={onClick}>{children}</button>;
}

function percentile(sorted: number[], percent: number) {
  const index = Math.max(0, Math.min(sorted.length - 1, (percent / 100) * (sorted.length - 1)));
  const low = Math.floor(index);
  const high = Math.ceil(index);
  return sorted[low] + (sorted[high] - sorted[low]) * (index - low);
}

function distance(left: [number, number], right: [number, number]) {
  return Math.hypot(left[0] - right[0], left[1] - right[1]);
}

export function pointInPolygon(point: [number, number], polygon: Array<[number, number]>) {
  let inside = false;
  for (let index = 0, previous = polygon.length - 1; index < polygon.length; previous = index++) {
    const [xi, yi] = polygon[index];
    const [xj, yj] = polygon[previous];
    const intersects = yi > point[1] !== yj > point[1]
      && point[0] < ((xj - xi) * (point[1] - yi)) / (yj - yi || Number.EPSILON) + xi;
    if (intersects) inside = !inside;
  }
  return inside;
}

function rectangleAttributes(points: Array<[number, number]>) {
  const start = points[0];
  const end = points.at(-1)!;
  return {
    x: Math.min(start[0], end[0]),
    y: Math.min(start[1], end[1]),
    width: Math.abs(end[0] - start[0]),
    height: Math.abs(end[1] - start[1]),
  };
}

function pxToUm([px, py]: [number, number], meta: ImageMeta, flipY = false): [number, number] {
  if (flipY) py = meta.full_height - py;
  const affine = meta.affine;
  return [
    affine[0][0] * px + affine[0][1] * py + affine[0][2],
    affine[1][0] * px + affine[1][1] * py + affine[1][2],
  ];
}

function umToPx([x, y]: [number, number], meta: ImageMeta, flipY: boolean): [number, number] {
  const affine = meta.affine;
  const determinant = affine[0][0] * affine[1][1] - affine[0][1] * affine[1][0];
  const dx = x - affine[0][2];
  const dy = y - affine[1][2];
  const px = (affine[1][1] * dx - affine[0][1] * dy) / determinant;
  let py = (-affine[1][0] * dx + affine[0][0] * dy) / determinant;
  if (flipY) py = meta.full_height - py;
  return [px, py];
}

function cividis(value: number): [number, number, number, number] {
  const stops = [
    [0, 32, 76, 110],
    [0.25, 40, 72, 110],
    [0.5, 87, 93, 109],
    [0.75, 150, 127, 87],
    [1, 253, 233, 69],
  ];
  const clamped = Math.max(0, Math.min(1, value));
  const right = stops.findIndex((stop) => stop[0] >= clamped);
  if (right <= 0) return [stops[0][1], stops[0][2], stops[0][3], 225];
  const left = stops[right - 1];
  const next = stops[right];
  const amount = (clamped - left[0]) / (next[0] - left[0]);
  return [1, 2, 3].map((index) => Math.round(left[index] + (next[index] - left[index]) * amount)).concat(225) as [number, number, number, number];
}

function cloneAffine(affine?: number[][] | null): number[][] {
  const source = affine?.length === 3 ? affine : [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  return source.map((row) => [...row]);
}

function affinePoint(affine: number[][], [x, y]: [number, number]): [number, number] {
  return [
    affine[0][0] * x + affine[0][1] * y + affine[0][2],
    affine[1][0] * x + affine[1][1] * y + affine[1][2],
  ];
}

function inverseAffinePoint(affine: number[][], [x, y]: [number, number]): [number, number] | null {
  const determinant = affine[0][0] * affine[1][1] - affine[0][1] * affine[1][0];
  if (Math.abs(determinant) < 1e-12) return null;
  const dx = x - affine[0][2];
  const dy = y - affine[1][2];
  return [
    (affine[1][1] * dx - affine[0][1] * dy) / determinant,
    (-affine[1][0] * dx + affine[0][0] * dy) / determinant,
  ];
}

function imageSourceCorners(width: number, height: number): Array<[number, number]> {
  return [[0, 0], [width, 0], [width, height], [0, height]];
}

function affineImageCorners(affine: number[][], width: number, height: number): Array<[number, number]> {
  return imageSourceCorners(width, height).map((point) => affinePoint(affine, point));
}

function affineBounds(affine: number[][], width: number, height: number): ImageMeta["bounds_um"] {
  const corners = affineImageCorners(affine, width, height);
  const xs = corners.map((point) => point[0]);
  const ys = corners.map((point) => point[1]);
  return {
    min_x: Math.min(...xs),
    max_x: Math.max(...xs),
    min_y: Math.min(...ys),
    max_y: Math.max(...ys),
  };
}

function bitmapImageCorners(
  affine: number[][],
  width: number,
  height: number,
  flipY: boolean,
): [[number, number], [number, number], [number, number], [number, number]] {
  const corners = affineImageCorners(affine, width, height);
  // DeckGL's four-corner BitmapLayer form is ordered by texture corners as
  // [left-bottom, left-top, right-top, right-bottom].  The affine corners
  // above are image-pixel [top-left, top-right, bottom-right, bottom-left].
  // Passing the affine order through directly rotates the texture by 90°.
  return flipY
    ? [corners[0], corners[3], corners[2], corners[1]]
    : [corners[3], corners[0], corners[1], corners[2]];
}

function resizeAffineFromCorner(
  affine: number[][],
  width: number,
  height: number,
  cornerIndex: number,
  draggedWorld: [number, number],
  lockAspect: boolean,
): number[][] {
  const sourceCorners = imageSourceCorners(width, height);
  const corner = sourceCorners[cornerIndex];
  const opposite = sourceCorners[(cornerIndex + 2) % 4];
  const draggedLocal = inverseAffinePoint(affine, draggedWorld);
  if (!corner || !opposite || !draggedLocal) return cloneAffine(affine);
  let scaleX = (draggedLocal[0] - opposite[0]) / (corner[0] - opposite[0]);
  let scaleY = (draggedLocal[1] - opposite[1]) / (corner[1] - opposite[1]);
  const minimumScale = 0.02;
  scaleX = Math.max(minimumScale, scaleX);
  scaleY = Math.max(minimumScale, scaleY);
  if (lockAspect) {
    const uniform = Math.abs(scaleX - 1) >= Math.abs(scaleY - 1) ? scaleX : scaleY;
    scaleX = Math.max(minimumScale, uniform);
    scaleY = Math.max(minimumScale, uniform);
  }
  const anchorWorld = affinePoint(affine, opposite);
  const next = cloneAffine(affine);
  next[0][0] = affine[0][0] * scaleX;
  next[1][0] = affine[1][0] * scaleX;
  next[0][1] = affine[0][1] * scaleY;
  next[1][1] = affine[1][1] * scaleY;
  next[0][2] = anchorWorld[0] - next[0][0] * opposite[0] - next[0][1] * opposite[1];
  next[1][2] = anchorWorld[1] - next[1][0] * opposite[0] - next[1][1] * opposite[1];
  return next;
}

function affineScaleRatios(affine: number[][], original: number[][]): [number, number] {
  const length = (matrix: number[][], column: number) => Math.hypot(matrix[0][column], matrix[1][column]);
  return [
    length(affine, 0) / Math.max(length(original, 0), 1e-12),
    length(affine, 1) / Math.max(length(original, 1), 1e-12),
  ];
}

function pointInAffineImage([x, y]: [number, number], affine: number[][], width: number, height: number): boolean {
  const determinant = affine[0][0] * affine[1][1] - affine[0][1] * affine[1][0];
  if (Math.abs(determinant) < 1e-12) return false;
  const dx = x - affine[0][2];
  const dy = y - affine[1][2];
  const px = (affine[1][1] * dx - affine[0][1] * dy) / determinant;
  const py = (-affine[1][0] * dx + affine[0][0] * dy) / determinant;
  return px >= 0 && px <= width && py >= 0 && py <= height;
}

function formatSigned(value: number): string {
  const normalized = Math.abs(value) < 0.005 ? 0 : value;
  return `${normalized >= 0 ? "+" : ""}${normalized.toFixed(2)}`;
}

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function formatMetric(value: number | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(3) : "—";
}

function mapMicroscopyPoint(layer: MicroscopyLayer, [px, py]: [number, number]): [number, number] {
  const tps = layer.display_transform?.thin_plate_spline;
  if (tps?.src?.length && tps.dst?.length === tps.src.length) {
    const params = tpsParameters(layer.id, tps.src, tps.dst, Number(tps.smoothing ?? 0));
    const values = [...tps.src.map((point) => { const radius = Math.hypot(px - point[0], py - point[1]); return radius > 0 ? radius * radius * Math.log(radius) : 0; }), 1, px, py];
    return [values.reduce((sum, value, index) => sum + value * params[index][0], 0), values.reduce((sum, value, index) => sum + value * params[index][1], 0)];
  }
  const affine = layer.display_transform?.affine ?? [[layer.pixel_size_x_um ?? 1, 0, 0], [0, layer.pixel_size_y_um ?? 1, 0], [0, 0, 1]];
  return [affine[0][0] * px + affine[0][1] * py + affine[0][2], affine[1][0] * px + affine[1][1] * py + affine[1][2]];
}

const TPS_CACHE = new Map<string, number[][]>();

function tpsParameters(id: string, src: number[][], dst: number[][], smoothing: number): number[][] {
  const key = `${id}:${JSON.stringify(src)}:${JSON.stringify(dst)}:${smoothing}`;
  const cached = TPS_CACHE.get(key);
  if (cached) return cached;
  const n = src.length;
  const size = n + 3;
  const matrix = Array.from({ length: size }, () => Array(size).fill(0));
  const rhs = Array.from({ length: size }, () => [0, 0]);
  const kernel = (a: number[], b: number[]) => { const r = Math.hypot(a[0] - b[0], a[1] - b[1]); return r > 0 ? r * r * Math.log(r) : 0; };
  for (let row = 0; row < n; row++) {
    for (let col = 0; col < n; col++) matrix[row][col] = kernel(src[row], src[col]) + (row === col ? smoothing : 0);
    matrix[row][n] = 1; matrix[row][n + 1] = src[row][0]; matrix[row][n + 2] = src[row][1];
    matrix[n][row] = 1; matrix[n + 1][row] = src[row][0]; matrix[n + 2][row] = src[row][1];
    rhs[row] = [dst[row][0], dst[row][1]];
  }
  const augmented = matrix.map((row, index) => [...row, ...rhs[index]]);
  for (let col = 0; col < size; col++) {
    let pivot = col;
    for (let row = col + 1; row < size; row++) if (Math.abs(augmented[row][col]) > Math.abs(augmented[pivot][col])) pivot = row;
    if (Math.abs(augmented[pivot][col]) < 1e-12) continue;
    [augmented[col], augmented[pivot]] = [augmented[pivot], augmented[col]];
    const divisor = augmented[col][col];
    for (let j = col; j < size + 2; j++) augmented[col][j] /= divisor;
    for (let row = 0; row < size; row++) {
      if (row === col) continue;
      const factor = augmented[row][col];
      if (!factor) continue;
      for (let j = col; j < size + 2; j++) augmented[row][j] -= factor * augmented[col][j];
    }
  }
  const params = augmented.map((row) => [row[size], row[size + 1]]);
  TPS_CACHE.set(key, params);
  return params;
}

type WorldBounds = { minX: number; maxX: number; minY: number; maxY: number };

type VisibleMicroscopyTile = {
  x: number;
  y: number;
  mappedCorners: Array<[number, number]>;
};

function microscopyTileGeometry(layer: MicroscopyLayer, level: number, x: number, y: number) {
  const count = 2 ** level;
  const left = x * layer.width / count;
  const right = (x + 1) * layer.width / count;
  const top = y * layer.height / count;
  const bottom = (y + 1) * layer.height / count;
  const centerX = (left + right) / 2;
  const centerY = (top + bottom) / 2;
  const sourceCorners: Array<[number, number]> = [
    [left, bottom],
    [left, top],
    [right, top],
    [right, bottom],
  ];
  // Mid-edge and centre samples keep the culling bounds conservative for TPS
  // registrations, whose edges need not remain straight in world space.
  const samples = [
    ...sourceCorners,
    [centerX, top],
    [right, centerY],
    [centerX, bottom],
    [left, centerY],
    [centerX, centerY],
  ] as Array<[number, number]>;
  const mappedSamples = samples.map((point) => mapMicroscopyPoint(layer, point));
  const xs = mappedSamples.map((point) => point[0]);
  const ys = mappedSamples.map((point) => point[1]);
  return {
    mappedCorners: mappedSamples.slice(0, 4),
    bounds: {
      minX: Math.min(...xs),
      maxX: Math.max(...xs),
      minY: Math.min(...ys),
      maxY: Math.max(...ys),
    },
  };
}

function worldBoundsIntersect(left: WorldBounds, right: WorldBounds): boolean {
  return left.maxX >= right.minX && left.minX <= right.maxX
    && left.maxY >= right.minY && left.minY <= right.maxY;
}

/**
 * Walk only visible branches of the tile pyramid.
 *
 * Iterating every tile is cheap at overview levels, but a 78k-pixel SVS has
 * 262,144 addressable tiles at level 9.  A quadtree walk lets DeckGL use that
 * full-resolution level while still creating only the handful of tiles in the
 * current viewport.
 */
function visibleMicroscopyTiles(layer: MicroscopyLayer, targetLevel: number, visible: WorldBounds): VisibleMicroscopyTile[] {
  const result: VisibleMicroscopyTile[] = [];
  const pending = [{ level: 0, x: 0, y: 0 }];
  while (pending.length) {
    const tile = pending.pop()!;
    const geometry = microscopyTileGeometry(layer, tile.level, tile.x, tile.y);
    if (!worldBoundsIntersect(geometry.bounds, visible)) continue;
    if (tile.level === targetLevel) {
      result.push({ x: tile.x, y: tile.y, mappedCorners: geometry.mappedCorners });
      continue;
    }
    const nextLevel = tile.level + 1;
    const nextX = tile.x * 2;
    const nextY = tile.y * 2;
    pending.push(
      { level: nextLevel, x: nextX, y: nextY },
      { level: nextLevel, x: nextX + 1, y: nextY },
      { level: nextLevel, x: nextX, y: nextY + 1 },
      { level: nextLevel, x: nextX + 1, y: nextY + 1 },
    );
  }
  return result;
}

function microscopyBitmapLayers(layer: MicroscopyLayer, projectKey: string, channel: string, opacity: number, viewState: any, surfaceSize: { width: number; height: number }) {
  const origin = mapMicroscopyPoint(layer, [0, 0]);
  const unitX = mapMicroscopyPoint(layer, [1, 0]);
  const unitY = mapMicroscopyPoint(layer, [0, 1]);
  const sourceScale = Math.max(
    Math.hypot(unitX[0] - origin[0], unitX[1] - origin[1]),
    Math.hypot(unitY[0] - origin[0], unitY[1] - origin[1]),
    1e-9,
  );
  const screenScale = 2 ** Number(viewState?.zoom ?? 0);
  const screenSpan = Math.max(layer.width, layer.height) * sourceScale * screenScale;
  const tileSize = layer.tile_size || 256;
  // Use every pyramid level exposed by the server.  The old level-6 ceiling
  // forced a 78k-pixel SVS to remain ~5x downsampled at maximum zoom.
  const zoom = Math.min(
    Math.max(0, Number(layer.max_zoom) || 0),
    Math.max(0, Math.ceil(Math.log2(Math.max(screenSpan / tileSize, 1)))),
  );
  const target = viewState?.target ?? [0, 0];
  const visible = {
    minX: Number(target[0]) - surfaceSize.width / (2 * screenScale),
    maxX: Number(target[0]) + surfaceSize.width / (2 * screenScale),
    minY: Number(target[1]) - surfaceSize.height / (2 * screenScale),
    maxY: Number(target[1]) + surfaceSize.height / (2 * screenScale),
  };
  return visibleMicroscopyTiles(layer, zoom, visible).map((tile) => new BitmapLayer({
    id: `microscopy-${layer.id}-${zoom}-${tile.x}-${tile.y}`,
    image: api.microscopyTileUrl(projectKey, layer.id, zoom, tile.x, tile.y, channel),
    bounds: tile.mappedCorners as any,
    opacity,
    pickable: false,
  }));
}

function formatNumber(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Missing";
  return Math.abs(value) >= 1000 || (value !== 0 && Math.abs(value) < 0.01) ? value.toExponential(2) : value.toFixed(2);
}

function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function escapeHtml(value: string) {
  return value.replace(/[&<>'"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[character]!);
}
