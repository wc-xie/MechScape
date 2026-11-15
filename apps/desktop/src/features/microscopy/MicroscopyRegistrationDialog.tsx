import { useMemo, useRef, useState } from "react";
import { LocateFixed, X } from "lucide-react";
import { api, MicroscopyLayer, SitesCollection } from "../../api/client";
import { LandmarkHandle } from "../registration/LandmarkHandle";
import { restoreLandmarkPairs } from "../registration/landmarks";
import { useLandmarkGestureGuard } from "../registration/useLandmarkGestureGuard";

type PointPair = { source: [number, number]; target: [number, number] };
type Method = "manual" | "affine" | "tps";

export function MicroscopyRegistrationDialog({ projectKey, layer, sites, onClose, onDone }: { projectKey: string; layer: MicroscopyLayer; sites: SitesCollection | null; onClose: () => void; onDone: () => void }) {
  const saved = layer.registration;
  const landmarkGesture = useLandmarkGestureGuard();
  const editableSaved = saved && (!saved.target_kind || saved.target_kind === "mechanomics") && ["tps", "affine"].includes(saved.method);
  const [pairs, setPairs] = useState<PointPair[]>(() => editableSaved ? restoreLandmarkPairs(saved.source_points_px ?? saved.thin_plate_spline?.src, saved.target_points_um ?? saved.thin_plate_spline?.dst) : []);
  const [pending, setPending] = useState<[number, number] | null>(null); const [method, setMethod] = useState<Method>(editableSaved ? saved.method as Method : "manual"); const [busy, setBusy] = useState(false); const [message, setMessage] = useState("");
  const bounds = useMemo(() => { const points = sites?.features.map((feature) => feature.geometry.coordinates) ?? []; if (!points.length) return { minX: 0, maxX: 1, minY: 0, maxY: 1 }; const minX = Math.min(...points.map((point) => point[0])); const maxX = Math.max(...points.map((point) => point[0])); const minY = Math.min(...points.map((point) => point[1])); const maxY = Math.max(...points.map((point) => point[1])); const padX = Math.max((maxX - minX) * 0.08, 1); const padY = Math.max((maxY - minY) * 0.08, 1); return { minX: minX - padX, maxX: maxX + padX, minY: minY - padY, maxY: maxY + padY }; }, [sites]);
  const rangeX = Math.max(bounds.maxX - bounds.minX, 1); const rangeY = Math.max(bounds.maxY - bounds.minY, 1); const fitScale = Math.max(Math.min(rangeX * 0.82 / layer.width, rangeY * 0.82 / layer.height), 1e-9);
  const [center, setCenter] = useState<[number, number]>([(bounds.minX + bounds.maxX) / 2, (bounds.minY + bounds.maxY) / 2]); const [scaleFactor, setScaleFactor] = useState(1); const [rotation, setRotation] = useState(0); const [flipX, setFlipX] = useState(false); const [flipY, setFlipY] = useState(false); const [previewOpacity, setPreviewOpacity] = useState(0.58);
  const drag = useRef<{ x: number; y: number; center: [number, number] } | null>(null); const canvas = useRef<HTMLDivElement>(null); const scale = fitScale * scaleFactor; const tile = api.microscopyTileUrl(projectKey, layer.id, 0, 0, 0, layer.default_channel || "composite", 2, 98);
  const addSourcePoint = (event: React.MouseEvent<HTMLDivElement>) => { if (busy || landmarkGesture.ignoreClick()) return; const rect = event.currentTarget.getBoundingClientRect(); setPending([Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) * layer.width, Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)) * layer.height]); };
  const addTargetPoint = (event: React.MouseEvent<SVGSVGElement>) => { if (!pending || busy || landmarkGesture.ignoreClick()) return; const rect = event.currentTarget.getBoundingClientRect(); const x = bounds.minX + ((event.clientX - rect.left) / rect.width) * rangeX; const y = bounds.maxY - ((event.clientY - rect.top) / rect.height) * rangeY; setPairs((current) => [...current, { source: pending, target: [x, y] }]); setPending(null); };
  const movePair = (index: number, side: "source" | "target", point: [number, number]) => { setPairs(current => current.map((pair, i) => i === index ? { ...pair, [side]: point } : pair)); setMessage(""); };
  const resetManual = () => { setCenter([(bounds.minX + bounds.maxX) / 2, (bounds.minY + bounds.maxY) / 2]); setScaleFactor(1); setRotation(0); setFlipX(false); setFlipY(false); };
  const moveManual = (event: React.PointerEvent<HTMLImageElement>) => { if (!drag.current || !canvas.current) return; const rect = canvas.current.getBoundingClientRect(); setCenter([drag.current.center[0] + (event.clientX - drag.current.x) / rect.width * rangeX, drag.current.center[1] - (event.clientY - drag.current.y) / rect.height * rangeY]); };
  const submit = async () => { setBusy(true); setMessage(""); try { if (method === "manual") await api.registerMicroscopy(projectKey, layer.id, { method: "manual", affine: manualAffine(layer, center, scale, rotation, flipX, flipY), target_kind: "mechanomics" }); else { const minimum = method === "tps" ? 6 : 3; if (pairs.length < minimum) { setMessage(`${method === "tps" ? "TPS" : "Affine"} registration needs at least ${minimum} non-collinear pairs.`); setBusy(false); return; } await api.registerMicroscopy(projectKey, layer.id, { method, source_points_px: pairs.map((pair) => pair.source), target_points: pairs.map((pair) => pair.target), smoothing: saved?.thin_plate_spline?.smoothing ?? 1, target_kind: "mechanomics" }); } onDone(); onClose(); } catch (cause) { setMessage(String(cause)); } finally { setBusy(false); } };
  return <div className="modal-backdrop" onClick={onClose}>
    <section className="microscopy-registration" role="dialog" aria-modal="true" onClick={event => event.stopPropagation()}>
      <header><div><span className="eyebrow">Preview & registration</span><h2><LocateFixed /> {layer.name}</h2></div><button className="icon-button" onClick={onClose} aria-label="Close" disabled={busy}><X /></button></header>
      <div className="registration-controls">
        <label>Transform<select disabled={busy} value={method} onChange={event => { setMethod(event.target.value as Method); setPending(null); setMessage(""); }}><option value="manual">Manual affine (drag)</option><option value="affine">Landmark affine (3+ pairs)</option><option value="tps">Thin-plate spline (6+ pairs)</option></select></label>
        {method === "manual" ? <>
          <label className="manual-slider"><span>Scale</span><input type="range" min="0.1" max="4" step="0.01" value={scaleFactor} disabled={busy} onChange={event => setScaleFactor(Number(event.target.value))} /></label>
          <label className="manual-slider"><span>Rotation</span><input type="range" min="-180" max="180" step="0.5" value={rotation} disabled={busy} onChange={event => setRotation(Number(event.target.value))} /></label>
          <button className={`button quiet compact ${flipX ? "active" : ""}`} disabled={busy} onClick={() => setFlipX(value => !value)}>Flip X</button>
          <button className={`button quiet compact ${flipY ? "active" : ""}`} disabled={busy} onClick={() => setFlipY(value => !value)}>Flip Y</button>
          <button className="button quiet compact" disabled={busy} onClick={resetManual}>Reset fit</button>
        </> : <><span>{pairs.length} paired landmarks</span><button className="button quiet compact" disabled={busy} onClick={() => { setPairs([]); setPending(null); }}>Clear</button></>}
      </div>
      {method === "manual" ? <>
        <div className="manual-registration-canvas" ref={canvas} style={{ aspectRatio: `${rangeX} / ${rangeY}` }}>
          <img className="manual-slide-overlay" src={tile} alt="Draggable microscopy slide" draggable={false}
            onPointerDown={event => { if (!busy) { event.currentTarget.setPointerCapture(event.pointerId); drag.current = { x: event.clientX, y: event.clientY, center }; } }}
            onPointerMove={moveManual} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
            style={{ left: `${(center[0] - bounds.minX) / rangeX * 100}%`, top: `${(bounds.maxY - center[1]) / rangeY * 100}%`, width: `${layer.width * scale / rangeX * 100}%`, height: `${layer.height * scale / rangeY * 100}%`, opacity: previewOpacity, transform: `translate(-50%, -50%) rotate(${rotation}deg) scale(${flipX ? -1 : 1}, ${flipY ? -1 : 1})` }} />
          <svg className="manual-sites-overlay" viewBox="0 0 100 100" preserveAspectRatio="none">{sites?.features.map(feature => {
            const [x, y] = feature.geometry.coordinates;
            return <circle key={String(feature.properties.niche_id)} cx={(x - bounds.minX) / rangeX * 100} cy={(bounds.maxY - y) / rangeY * 100} r="0.42" vectorEffect="non-scaling-stroke" />;
          })}</svg>
        </div>
        <div className="manual-registration-footer"><label>Slide opacity<input type="range" min="0.1" max="1" step="0.05" value={previewOpacity} onChange={event => setPreviewOpacity(Number(event.target.value))} /></label><span>{scale.toPrecision(4)} µm/px · {rotation.toFixed(1)}°</span></div>
      </> : <div className="microscopy-registration-grid">
        <div className="registration-image-panel" role="group" aria-label="Microscopy source landmark map" style={{ aspectRatio: `${layer.width} / ${layer.height}` }} onPointerDownCapture={landmarkGesture.onPointerDownCapture} onClick={addSourcePoint}>
          <img src={tile} alt="Microscopy overview" draggable={false} />
          {pending && <span className="registration-cross" style={{ left: `${pending[0] / layer.width * 100}%`, top: `${pending[1] / layer.height * 100}%` }} />}
          {pairs.map((pair, index) => <LandmarkHandle key={index} mode="html" position={[pair.source[0] / layer.width * 100, pair.source[1] / layer.height * 100]} point={pair.source} span={[layer.width, layer.height]} number={index + 1} label={`Source landmark ${index + 1}`} disabled={busy} onChange={point => movePair(index, "source", point)} />)}
        </div>
        <svg className="registration-sites-panel" viewBox="0 0 100 100" preserveAspectRatio="none" role="group" aria-label="Microscopy target landmark map" onPointerDownCapture={landmarkGesture.onPointerDownCapture} onClick={addTargetPoint}>
          {sites?.features.map(feature => { const [x, y] = feature.geometry.coordinates; return <circle key={String(feature.properties.niche_id)} cx={(x - bounds.minX) / rangeX * 100} cy={(bounds.maxY - y) / rangeY * 100} r="0.65" />; })}
          {pairs.map((pair, index) => <LandmarkHandle key={index} position={[(pair.target[0] - bounds.minX) / rangeX * 100, (bounds.maxY - pair.target[1]) / rangeY * 100]} point={pair.target} span={[rangeX, -rangeY]} number={index + 1} label={`Target landmark ${index + 1}`} disabled={busy} onChange={point => movePair(index, "target", point)} />)}
        </svg>
      </div>}
      {message && <p className="form-error">{message}</p>}
      <footer><button className="button quiet" disabled={busy} onClick={onClose}>Cancel</button><button className="button primary" disabled={busy || layer.offline} onClick={submit}>{busy ? "Registering…" : method === "manual" ? "Save manual registration" : "Save registration"}</button></footer>
    </section>
  </div>;
}

function manualAffine(layer: MicroscopyLayer, center: [number, number], scale: number, rotation: number, flipX: boolean, flipY: boolean) { const angle = rotation * Math.PI / 180; const cos = Math.cos(angle); const sin = Math.sin(angle); const fx = flipX ? -1 : 1; const fy = flipY ? -1 : 1; const a = scale * fx * cos; const b = -scale * fy * sin; const c = -scale * fx * sin; const d = -scale * fy * cos; const tx = center[0] - a * layer.width / 2 - b * layer.height / 2; const ty = center[1] - c * layer.width / 2 - d * layer.height / 2; return [[a, b, tx], [c, d, ty], [0, 0, 1]]; }
