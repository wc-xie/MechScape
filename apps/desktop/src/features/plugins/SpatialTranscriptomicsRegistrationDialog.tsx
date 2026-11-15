import { useEffect, useMemo, useRef, useState } from "react";
import { LocateFixed, RotateCcw, X } from "lucide-react";
import { ImageMeta, ModalityLayer, SpatialRegistrationRequest, SpatialSpot, SitesCollection, api } from "../../api/client";
import { spatialModalityLabel, spatialSourceUnit } from "./spatialPointLayers";
import { LandmarkHandle } from "../registration/LandmarkHandle";
import { restoreLandmarkPairs } from "../registration/landmarks";
import { useLandmarkGestureGuard } from "../registration/useLandmarkGestureGuard";
import { useSpatialRegistrationPreview } from "../registration/useSpatialRegistrationPreview";
import { isCurrentPreview } from "../registration/PreviewQueue";
import { useRegistrationViewport } from "../registration/useRegistrationViewport";
import { RegistrationViewportControls } from "../registration/RegistrationViewportControls";

type Point = [number, number];
type Pair = { source: Point; target: Point };
type Bounds = { midX: number; midY: number; span: number };
type Method = "affine" | "manual_affine" | "tps" | "similarity" | "euclidean";

function boundsFor(points: Point[]): Bounds {
  if (!points.length) return { midX: 0, midY: 0, span: 1 };
  const xs = points.map((point) => point[0]);
  const ys = points.map((point) => point[1]);
  const minX = Math.min(...xs); const maxX = Math.max(...xs);
  const minY = Math.min(...ys); const maxY = Math.max(...ys);
  return { midX: (minX + maxX) / 2, midY: (minY + maxY) / 2, span: Math.max(maxX - minX, maxY - minY, 1) / 0.88 };
}

function screenPoint(point: Point, bounds: Bounds, source: boolean): Point {
  return [50 + (point[0] - bounds.midX) / bounds.span * 100, 50 + (point[1] - bounds.midY) / bounds.span * (source ? 100 : -100)];
}

function mapClick(event: React.MouseEvent<SVGSVGElement>, bounds: Bounds, source: boolean): Point {
  const rect = event.currentTarget.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width * 100;
  const y = (event.clientY - rect.top) / rect.height * 100;
  return [bounds.midX + (x - 50) / 100 * bounds.span, bounds.midY + (y - 50) / 100 * bounds.span * (source ? 1 : -1)];
}

function tissueCorners(meta: ImageMeta): Point[] {
  const matrix = meta.affine;
  return [[0, 0], [meta.full_width, 0], [meta.full_width, meta.full_height], [0, meta.full_height]].map(([x, y]) => [
    matrix[0][0] * x + matrix[0][1] * y + matrix[0][2],
    matrix[1][0] * x + matrix[1][1] * y + matrix[1][2],
  ]);
}

function tissueSvgTransform(meta: ImageMeta, bounds: Bounds): string {
  const matrix = meta.affine;
  const scale = 100 / bounds.span;
  return `matrix(${scale * matrix[0][0]} ${-scale * matrix[1][0]} ${scale * matrix[0][1]} ${-scale * matrix[1][1]} ${50 + scale * (matrix[0][2] - bounds.midX)} ${50 - scale * (matrix[1][2] - bounds.midY)})`;
}

export function SpatialTranscriptomicsRegistrationDialog({ projectKey, layer, imageCoordinateSystem, onClose, onDone }: {
  projectKey: string;
  layer: ModalityLayer;
  imageCoordinateSystem: "stage_um" | "registered";
  onClose: () => void;
  onDone: (layer: ModalityLayer) => Promise<void>;
}) {
  const isMsi = layer.modality === "spatial_metabolomics";
  const sourceYDown = !isMsi;
  const sourceMapLabel = isMsi ? "MSI source landmark map" : "ST source landmark map";
  const [spots, setSpots] = useState<SpatialSpot[]>([]);
  const [sites, setSites] = useState<SitesCollection | null>(null);
  const [tissue, setTissue] = useState<{ meta: ImageMeta; url: string } | null>(null);
  const [showTissue, setShowTissue] = useState(true);
  const [tissueOpacity, setTissueOpacity] = useState(0.65);
  const savedTransform = layer.transforms?.find(item => item.id === layer.active_transform_id);
  const [pairs, setPairs] = useState<Pair[]>(() => restoreLandmarkPairs(savedTransform?.source_landmarks_px, savedTransform?.target_landmarks_um));
  const [method, setMethod] = useState<Method>(() => ["tps", "affine", "similarity", "euclidean"].includes(savedTransform?.method ?? "") ? savedTransform!.method as Method : "affine");
  const [smoothing, setSmoothing] = useState(savedTransform?.thin_plate_spline?.smoothing ?? 0);
  const previewer = useSpatialRegistrationPreview(projectKey, layer.id);
  const [livePreview, setLivePreview] = useState(true);
  const landmarkGesture = useLandmarkGestureGuard();
  const landmarkMode = method !== 'manual_affine';
  const minimumPairs = method === 'tps' ? 6 : method === 'affine' ? 4 : 3;
  const [pending, setPending] = useState<Point | null>(null);
  const [selectedVersion, setSelectedVersion] = useState(layer.active_transform_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [center, setCenter] = useState<Point | null>(null);
  const [scaleFactor, setScaleFactor] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [flipX, setFlipX] = useState(false);
  const [flipY, setFlipY] = useState(sourceYDown);
  const drag = useRef<{ x: number; y: number; center: Point } | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.spatialTranscriptomicsSpots(projectKey, layer.id, 0, 20000), api.sites(projectKey)]).then(([source, target]) => {
      if (!cancelled) { setSpots(source.spots); setSites(target); }
    }).catch((cause) => { if (!cancelled) setError(String(cause)); });
    return () => { cancelled = true; };
  }, [projectKey, layer.id]);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    api.imageMeta(projectKey, imageCoordinateSystem).then((image) => {
      objectUrl = image.url;
      if (cancelled) URL.revokeObjectURL(image.url);
      else setTissue(image);
    }).catch(() => { if (!cancelled) setTissue(null); });
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [projectKey, imageCoordinateSystem]);

  const targetPoints = useMemo(() => (sites?.features ?? []).map((site) => site.geometry.coordinates as Point), [sites]);
  const sourceFitBounds = useMemo(() => boundsFor(spots.map((spot) => [spot.x, spot.y])), [spots]);
  const targetFitBounds = useMemo(() => boundsFor([...targetPoints, ...(tissue ? tissueCorners(tissue.meta) : [])]), [targetPoints, tissue]);
  const sourceView = useRegistrationViewport(sourceFitBounds, sourceYDown, `${projectKey}:${layer.id}`);
  const targetView = useRegistrationViewport(targetFitBounds, false, `${projectKey}:${layer.id}`);
  const sourceBounds = sourceView.bounds;
  const targetBounds = targetView.bounds;
  const sourceDisplay = useMemo(() => spots.filter((_, index) => index % Math.max(1, Math.ceil(spots.length / 3000)) === 0), [spots]);
  const targetDisplay = useMemo(() => targetPoints.filter((_, index) => index % Math.max(1, Math.ceil(targetPoints.length / 3000)) === 0), [targetPoints]);
  const fitScale = targetFitBounds.span / sourceFitBounds.span;
  const manualCenter = center ?? [targetFitBounds.midX, targetFitBounds.midY];
  const angle = rotation * Math.PI / 180;
  const sx = fitScale * scaleFactor * (flipX ? -1 : 1);
  const sy = fitScale * scaleFactor * (flipY ? -1 : 1);
  const a = sx * Math.cos(angle); const b = -sy * Math.sin(angle);
  const c = sx * Math.sin(angle); const d = sy * Math.cos(angle);
  const manualAffine = [
    [a, b, manualCenter[0] - a * sourceFitBounds.midX - b * sourceFitBounds.midY],
    [c, d, manualCenter[1] - c * sourceFitBounds.midX - d * sourceFitBounds.midY],
    [0, 0, 1],
  ];

  const previewBody: SpatialRegistrationRequest = method !== "manual_affine" ? {
    method, source_points_px: pairs.map(pair => pair.source), target_points_um: pairs.map(pair => pair.target), smoothing,
  } : { method, affine: manualAffine };
  const previewKey = JSON.stringify(previewBody);
  const currentKey = useRef(previewKey);
  currentKey.current = previewKey;
  const validPreview = Boolean(spots.length && targetPoints.length) && (landmarkMode ? pairs.length >= minimumPairs :
    Number.isFinite(scaleFactor) && scaleFactor > 0 && Number.isFinite(rotation) && manualCenter.every(Number.isFinite)) &&
    (method !== "tps" || Number.isFinite(smoothing) && smoothing >= 0);
  const preview = previewer.state.value?.method === method ? previewer.state.value : null;
  const previewCurrent = validPreview && isCurrentPreview(previewer.state, previewKey);
  const previewUpdating = previewer.state.status === "updating";
  const visibleError = error || previewer.state.error;

  useEffect(() => { previewer.cancel(); }, [method, previewer.cancel]);
  useEffect(() => {
    if (busy) { previewer.cancel(false); return; }
    if (method !== "tps" || !livePreview) return;
    if (validPreview) previewer.request(previewBody);
    else previewer.cancel();
  }, [previewKey, validPreview, method, livePreview, busy, previewer.request, previewer.cancel]);

  const clearPreview = () => {
    if (method !== "tps" || !livePreview) previewer.cancel();
    setError("");
  };
  const movePair = (index: number, side: "source" | "target", point: Point) => {
    setPairs(current => current.map((pair, i) => i === index ? { ...pair, [side]: point } : pair));
    clearPreview();
  };
  const addTarget = (event: React.MouseEvent<SVGSVGElement>) => {
    if (!pending || busy || landmarkGesture.ignoreClick() || targetView.ignoreClick()) return;
    const target = mapClick(event, targetBounds, false);
    setPairs((current) => [...current, { source: pending, target }]);
    setPending(null);
    clearPreview();
  };
  const makePreview = () => {
    if (busy || !validPreview) return;
    setError("");
    previewer.request(previewBody, true);
  };
  const commit = async () => {
    if (busy || !preview || !validPreview || !isCurrentPreview(previewer.state, currentKey.current)) return;
    setBusy(true); setError("");
    try { await onDone(await api.commitSpatialRegistration(projectKey, layer.id, preview.candidate_id)); onClose(); }
    catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };
  const activate = async (transformId: string | null) => {
    setBusy(true); setError("");
    try { await onDone(await api.activateSpatialRegistration(projectKey, layer.id, transformId)); onClose(); }
    catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };
  const previewSpots = useMemo(() => new Map(preview?.preview_spots?.map(spot => [spot.barcode, [spot.x, spot.y] as Point]) ?? []), [preview]);
  const projected = (source: Point, barcode?: string): Point | null => {
    if (method === 'tps') {
      if (barcode) return previewSpots.get(barcode) ?? null;
      if (!previewCurrent) return null;
      const index = pairs.findIndex(pair => pair.source === source);
      const vector = preview?.residual_vectors_um[index];
      return vector ? [pairs[index].target[0] - vector[0], pairs[index].target[1] - vector[1]] : null;
    }
    const matrix = method === "manual_affine" ? manualAffine : preview?.affine;
    if (!matrix) return null;
    return [matrix[0][0] * source[0] + matrix[0][1] * source[1] + matrix[0][2], matrix[1][0] * source[0] + matrix[1][1] * source[1] + matrix[1][2]];
  };
  const resetManual = () => { setCenter(null); setScaleFactor(1); setRotation(0); setFlipX(false); setFlipY(sourceYDown); clearPreview(); };
  const moveManual = (event: React.PointerEvent<SVGSVGElement>) => {
    if (!drag.current) return;
    const rect = event.currentTarget.getBoundingClientRect();
    setCenter([drag.current.center[0] + (event.clientX - drag.current.x) / rect.width * targetBounds.span, drag.current.center[1] - (event.clientY - drag.current.y) / rect.height * targetBounds.span]);
    clearPreview();
  };

  return <div className="modal-backdrop" onMouseDown={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}><section className="st-registration" role="dialog" aria-modal="true" aria-labelledby="st-registration-title" data-preview-state={previewUpdating ? "updating" : previewCurrent ? "current" : preview ? "stale" : "idle"}>
    <header><div><span className="eyebrow">{spatialModalityLabel(layer)} registration</span><h2 id="st-registration-title"><LocateFixed /> {layer.name}</h2></div><button className="icon-button" title="Close" aria-label="Close" disabled={busy} onClick={onClose}><X /></button></header>
    <div className="st-registration-steps"><label>Method<select aria-label="Registration method" disabled={busy} value={method} onChange={(event) => { setMethod(event.target.value as Method); setPending(null); clearPreview(); }}><option value="affine">Affine · paired landmarks</option><option value="manual_affine">Manual affine · visual</option><option value="tps">Thin-plate spline (TPS)</option><option value="similarity">Similarity</option><option value="euclidean">Rigid</option></select></label>{method === 'tps' && <><label>Smoothing<input type="number" aria-label="TPS smoothing" min="0" step="0.1" disabled={busy} value={smoothing} onChange={event => {setSmoothing(Number(event.target.value)); clearPreview();}} /></label><label className="st-live-check"><input type="checkbox" aria-label="Live TPS preview" checked={livePreview} disabled={busy} onChange={event => { setLivePreview(event.target.checked); if (!event.target.checked) previewer.cancel(false); }} />Live preview</label></>}<span>{landmarkMode ? `${minimumPairs}+ paired landmarks` : 'Manual affine'}</span></div>
    {method === "manual_affine" && <div className="st-manual-controls">
      <label>Stage X (µm)<input type="number" step="1" value={Number(manualCenter[0].toFixed(2))} onChange={(event) => { setCenter([Number(event.target.value), manualCenter[1]]); clearPreview(); }} /></label>
      <label>Stage Y (µm)<input type="number" step="1" value={Number(manualCenter[1].toFixed(2))} onChange={(event) => { setCenter([manualCenter[0], Number(event.target.value)]); clearPreview(); }} /></label>
      <label>Scale<input type="number" min="0.01" max="100" step="0.05" value={scaleFactor} onChange={(event) => { setScaleFactor(Number(event.target.value)); clearPreview(); }} /></label>
      <label>Rotation (°)<input type="number" min="-180" max="180" step="1" value={rotation} onChange={(event) => { setRotation(Number(event.target.value)); clearPreview(); }} /></label>
      <label className="st-manual-check"><input type="checkbox" checked={flipX} onChange={(event) => { setFlipX(event.target.checked); clearPreview(); }} /> Flip X</label>
      <label className="st-manual-check"><input type="checkbox" checked={flipY} onChange={(event) => { setFlipY(event.target.checked); clearPreview(); }} /> Flip Y</label>
      <button className="button quiet compact" onClick={resetManual}><RotateCcw /> Reset fit</button>
    </div>}
    <div className="st-registration-maps" aria-busy={previewUpdating} data-preview-candidate={preview?.candidate_id}>
      <div><div className="st-registration-map-header"><strong>{isMsi ? 'MSI' : 'ST'} spots · {spatialSourceUnit(layer)}</strong></div>
        <RegistrationViewportControls name="source" viewport={sourceView} />
        <svg ref={sourceView.ref} className={sourceView.panMode ? "registration-map-pan" : undefined} data-panning={sourceView.panning} viewBox="0 0 100 100" preserveAspectRatio="none" role="group" aria-label={sourceMapLabel}
          onPointerDownCapture={event => { landmarkGesture.onPointerDownCapture(event); sourceView.onPointerDownCapture(event); }}
          onPointerMoveCapture={sourceView.onPointerMoveCapture} onPointerUpCapture={sourceView.onPointerUpCapture} onPointerCancelCapture={sourceView.onPointerCancelCapture} onLostPointerCapture={sourceView.onLostPointerCapture}
          onClick={(event) => { if (landmarkMode && !busy && !landmarkGesture.ignoreClick() && !sourceView.ignoreClick()) { setPending(mapClick(event, sourceBounds, sourceYDown)); clearPreview(); } }}>
        <rect width="100" height="100" />
        {sourceDisplay.map((spot) => { const [x, y] = screenPoint([spot.x, spot.y], sourceBounds, sourceYDown); return <circle className="source-spot" key={spot.barcode} cx={x} cy={y} r="0.33" />; })}
        {landmarkMode && pairs.map((pair, index) => <LandmarkHandle key={index} position={screenPoint(pair.source, sourceBounds, sourceYDown)} point={pair.source} span={[sourceBounds.span, sourceYDown ? sourceBounds.span : -sourceBounds.span]} number={index + 1} label={`Source landmark ${index + 1}`} disabled={busy || sourceView.panMode} onStart={clearPreview} onChange={point => movePair(index, "source", point)} />)}
        {landmarkMode && pending && (() => { const [x, y] = screenPoint(pending, sourceBounds, sourceYDown); return <circle className="pair-pending" cx={x} cy={y} r="1.2" />; })()}
      </svg></div>
      <div><div className="st-registration-map-header"><strong>Mechanomics niches · {imageCoordinateSystem === "registered" ? "registered tissue" : "stage µm"}</strong>{tissue && <><label><input type="checkbox" checked={showTissue} onChange={(event) => setShowTissue(event.target.checked)} /> Tissue</label><input type="range" aria-label="Tissue image opacity" min="0.1" max="1" step="0.05" value={tissueOpacity} disabled={!showTissue} onChange={(event) => setTissueOpacity(Number(event.target.value))} /></>}</div>
        <RegistrationViewportControls name="target" viewport={targetView} />
        <svg ref={targetView.ref} className={targetView.panMode ? "registration-map-pan" : method === "manual_affine" ? "st-manual-target" : ""} data-panning={targetView.panning} viewBox="0 0 100 100" preserveAspectRatio="none" role="group" aria-label="Mechanomics target landmark map"
          onPointerDownCapture={event => { landmarkGesture.onPointerDownCapture(event); targetView.onPointerDownCapture(event); }}
          onPointerMoveCapture={targetView.onPointerMoveCapture} onPointerUpCapture={targetView.onPointerUpCapture} onPointerCancelCapture={targetView.onPointerCancelCapture} onLostPointerCapture={targetView.onLostPointerCapture}
          onClick={landmarkMode ? addTarget : undefined} onPointerDown={method === "manual_affine" && !busy ? (event) => { if (event.button !== 0 || targetView.ignoreClick()) return; event.currentTarget.setPointerCapture(event.pointerId); drag.current = { x: event.clientX, y: event.clientY, center: [manualCenter[0], manualCenter[1]] }; } : undefined} onPointerMove={method === "manual_affine" ? moveManual : undefined} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
        <rect width="100" height="100" />
        {tissue && showTissue && <image className="st-registration-tissue" href={tissue.url} width={tissue.meta.full_width} height={tissue.meta.full_height} preserveAspectRatio="none" transform={tissueSvgTransform(tissue.meta, targetBounds)} opacity={tissueOpacity} />}
        {targetDisplay.map((point, index) => { const [x, y] = screenPoint(point, targetBounds, false); return <circle className="target-niche" key={index} cx={x} cy={y} r="0.6" />; })}
        {(preview || method === "manual_affine") && <g className={method === "tps" && !previewCurrent ? "preview-pending" : undefined}>{sourceDisplay.map((spot) => { const mapped = projected([spot.x, spot.y], spot.barcode); if (!mapped) return null; const [x, y] = screenPoint(mapped, targetBounds, false); return <circle className="preview-spot" key={spot.barcode} cx={x} cy={y} r="0.27" />; })}</g>}
        {landmarkMode && pairs.map((pair, index) => { const [x, y] = screenPoint(pair.target, targetBounds, false); const mapped = projected(pair.source); const position = mapped ? screenPoint(mapped, targetBounds, false) : null; return <g key={index}>{position && <line className="pair-residual" x1={position[0]} y1={position[1]} x2={x} y2={y} />}<LandmarkHandle position={[x, y]} point={pair.target} span={[targetBounds.span, -targetBounds.span]} number={index + 1} label={`Target landmark ${index + 1}`} disabled={busy || targetView.panMode} onStart={clearPreview} onChange={point => movePair(index, "target", point)} /></g>; })}
      </svg></div>
    </div>
    <div className="st-registration-status"><span>{spots.length.toLocaleString()} source spots · {targetPoints.length.toLocaleString()} niches</span>{landmarkMode && <span>{pairs.length} paired landmarks{pending ? " · choose matching target" : ""}</span>}<span role="status">{previewUpdating ? "Updating preview" : preview && !previewCurrent ? "Preview out of date" : ""}</span>{preview && previewCurrent && <strong>{preview.rms_error_um === null ? "Manual alignment · no landmark error estimate" : `RMS ${preview.rms_error_um.toFixed(2)} µm`}</strong>}</div>
    {preview && previewCurrent && landmarkMode && <div className="st-registration-residuals">{preview.residuals_um.map((value, index) => <span key={index}>#{index + 1} {value.toFixed(2)} µm</span>)}</div>}
    {visibleError && <p className="panel-error" role="alert">{visibleError}</p>}
    <footer><div>{landmarkMode && <><button className="button quiet compact" disabled={busy || (!pairs.length && !pending)} onClick={() => { if (pending) setPending(null); else setPairs((current) => current.slice(0, -1)); clearPreview(); }}><RotateCcw /> Undo pair</button><button className="button quiet compact" disabled={busy || (!pairs.length && !pending)} onClick={() => { setPairs([]); setPending(null); clearPreview(); }}>Clear</button></>}</div><div><button className="button secondary" disabled={busy || previewUpdating || !validPreview} onClick={makePreview}>Preview alignment</button><button className="button primary" disabled={busy || !previewCurrent} onClick={() => void commit()}>{busy ? "Working…" : "Commit registration"}</button></div></footer>
    {(layer.transforms?.length ?? 0) > 0 && <div className="st-registration-history"><label>Saved versions<select aria-label="Registration version" value={selectedVersion} onChange={(event) => setSelectedVersion(event.target.value)}><option value="">No active registration</option>{layer.transforms?.map((item) => <option key={item.id} value={item.id}>{item.created_at.slice(0, 16)} · {item.method === "manual_affine" ? "Manual affine" : `RMS ${item.rms_error_um?.toFixed(2) ?? "–"} µm`}</option>)}</select></label><button className="button quiet compact" disabled={busy || selectedVersion === (layer.active_transform_id ?? "")} onClick={() => void activate(selectedVersion || null)}>Activate</button></div>}
  </section></div>;
}
