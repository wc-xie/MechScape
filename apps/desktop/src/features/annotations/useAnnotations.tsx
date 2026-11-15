import { useEffect, useMemo, useRef, useState } from "react";
import { OrthographicViewport } from "@deck.gl/core";
import { PolygonLayer, ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import { Check, Download, Eye, EyeOff, Lock, MapPin, MousePointer2, Pentagon, Redo2, RotateCcw, Square, Tags, Trash2, Undo2, X } from "lucide-react";
import { AnnotationDocument, SpatialAnnotation, api } from "../../api/client";
import { contains, moveVertex, Point, rectangle, rgb } from "./geometry";

export interface AnnotationPopulation { id: string; name: string; points: Array<{ id: string; point: Point }> }
type Mode = "edit" | "point" | "rectangle" | "polygon";
const clone = (item: SpatialAnnotation): SpatialAnnotation => ({ ...item, points: item.points.map(point => [...point]), layer_ids: [...item.layer_ids] });

export function useAnnotations({ projectKey, frame, readOnly, suspended = false, ySign = 1, viewState, size, populations, layerOptions, onSelectNiches, onEnter }: {
  projectKey: string; frame: string; readOnly: boolean; suspended?: boolean; viewState: any;
  size: { width: number; height: number }; populations: AnnotationPopulation[];
  layerOptions: Array<{ id: string; name: string }>; onSelectNiches?: (ids: string[]) => void;
  ySign?: number; onEnter?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [document, setDocument] = useState<AnnotationDocument | null>(null);
  const [draft, setDraft] = useState<SpatialAnnotation | null>(null);
  const [mode, setMode] = useState<Mode>("edit");
  const [drawing, setDrawing] = useState<Point[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState<SpatialAnnotation[][]>([]);
  const [redo, setRedo] = useState<SpatialAnnotation[][]>([]);
  const active = open && !suspended;
  const savedDraft = document?.annotations.find(item => item.id === draft?.id);
  const dirty = Boolean(drawing.length || draft && JSON.stringify(draft) !== JSON.stringify(savedDraft));
  const canLeave = () => !dirty || window.confirm("Discard unsaved annotation changes?");
  const scope = `${projectKey}:${frame}`;
  const currentScope = useRef(scope); currentScope.current = scope;
  const writing = useRef(false);
  const drag = useRef<{ index: number; from: Point; original: SpatialAnnotation; pointer: number } | null>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    let cancelled = false;
    setDocument(null); setDraft(null); setDrawing([]); setMode("edit"); setUndo([]); setRedo([]); setError("");
    api.annotations(projectKey).then(value => { if (!cancelled) setDocument(value); }).catch(cause => { if (!cancelled) setError(String(cause)); });
    return () => { cancelled = true; };
  }, [projectKey, frame]);
  const reload = async () => {
    const target = scope;
    try {
      const value = await api.annotations(projectKey);
      if (mounted.current && currentScope.current === target) { setDocument(value); setUndo([]); setRedo([]); setDraft(null); setError(""); }
    } catch (cause) { if (mounted.current && currentScope.current === target) setError(String(cause)); }
  };
  const persist = async (next: SpatialAnnotation[], direction: "edit" | "undo" | "redo" = "edit") => {
    if (!document || writing.current || readOnly) return;
    const target = scope, previous = document.annotations;
    writing.current = true; setBusy(true); setError("");
    try {
      const saved = await api.saveAnnotations(projectKey, { revision: document.revision, annotations: next });
      if (!mounted.current || currentScope.current !== target) return;
      setDocument(saved); setDraft(null); setDrawing([]); setMode("edit");
      if (direction === "edit") { setUndo(current => [...current.slice(-49), previous]); setRedo([]); }
      else if (direction === "undo") { setUndo(current => current.slice(0, -1)); setRedo(current => [...current, previous]); }
      else { setRedo(current => current.slice(0, -1)); setUndo(current => [...current, previous]); }
    } catch (cause) { if (mounted.current && currentScope.current === target) setError(String(cause)); }
    finally { writing.current = false; if (mounted.current) setBusy(false); }
  };
  const viewport = useMemo(() => new OrthographicViewport({ ...viewState, width: Math.max(size.width, 1), height: Math.max(size.height, 1) }), [viewState, size.width, size.height]);
  const screen = (point: Point): Point => { const p = viewport.project([point[0], point[1] * ySign, 0]); return [p[0], p[1]]; };
  const world = (event: { clientX: number; clientY: number; currentTarget: SVGSVGElement }): Point => {
    const rect = event.currentTarget.getBoundingClientRect();
    const point = viewport.unproject([event.clientX - rect.left, event.clientY - rect.top]);
    return [point[0], point[1] / ySign];
  };
  const cancel = () => { setDraft(null); setDrawing([]); setMode("edit"); drag.current = null; };
  const create = (points: Point[], kind: "point" | "polygon") => {
    setDraft({ id: crypto.randomUUID(), name: kind === "point" ? "Annotation" : "ROI", note: "", color: "#d98b39", kind, frame, points, layer_ids: [], visible: true, locked: false });
    setDrawing([]); setMode("edit");
  };
  const finishPolygon = () => {
    const points = drawing.filter((point, index) => !index || point[0] !== drawing[index - 1][0] || point[1] !== drawing[index - 1][1]);
    if (points.length >= 3) create(points, "polygon");
  };
  useEffect(() => {
    if (!active) return;
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) { event.preventDefault(); cancel(); }
      if (event.key === "Enter" && mode === "polygon" && !(event.target instanceof HTMLInputElement) && !(event.target instanceof HTMLTextAreaElement)) { event.preventDefault(); finishPolygon(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [active, mode, drawing, busy]);
  useEffect(() => { if (suspended) cancel(); }, [suspended]);
  useEffect(() => {
    if (!dirty) return;
    const leave = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [dirty]);
  const records = (document?.annotations ?? []).filter(item => item.frame === frame);
  const visible = records.filter(item => item.visible && item.id !== draft?.id);
  if (draft) visible.push(draft);
  const members = useMemo(() => draft?.kind === "polygon" ? populations.filter(group => !draft.layer_ids.length || draft.layer_ids.includes(group.id)).map(group => ({ ...group, points: group.points.filter(item => contains(draft.points, item.point)) })) : [], [draft, populations]);
  const choose = (item: SpatialAnnotation) => { if (!busy && canLeave()) { setOpen(true); setMode("edit"); setDrawing([]); setDraft(clone(item)); setError(""); } };
  const polygonData = visible.filter(item => item.kind === "polygon");
  const layers = [
    new PolygonLayer<SpatialAnnotation>({ id: "annotation-rois", data: polygonData, getPolygon: item => item.points.map(point => [point[0], point[1] * ySign]),
      getFillColor: item => [...rgb(item.color), item.id === draft?.id ? 45 : 22], getLineColor: item => [...rgb(item.color), 240], stroked: true,
      getLineWidth: item => item.id === draft?.id ? 3 : 1.5, lineWidthUnits: "pixels", pickable: active && mode === "edit", onClick: ({ object }) => { if (object) choose(object); return true; } }),
    new ScatterplotLayer<SpatialAnnotation>({ id: "annotation-pins", data: visible.filter(item => item.kind === "point"), getPosition: item => [item.points[0][0], item.points[0][1] * ySign],
      getRadius: 6, radiusUnits: "pixels", getFillColor: item => [...rgb(item.color), 255], stroked: true, getLineColor: [255, 255, 255], getLineWidth: 1.5, lineWidthUnits: "pixels",
      pickable: active && mode === "edit", onClick: ({ object }) => { if (object) choose(object); return true; } }),
    new ScatterplotLayer<{ id: string; point: Point; population: string }>({ id: "annotation-members", data: active ? members.flatMap(group => group.points.map(item => ({ ...item, population: group.id }))) : [], getPosition: item => [item.point[0], item.point[1] * ySign],
      getRadius: item => item.population === "mechanomics" ? 7 : 2, radiusUnits: "pixels", filled: false, stroked: true,
      getLineColor: item => item.population === "mechanomics" ? [255, 255, 255, 220] : [...rgb(draft?.color ?? "#d98b39"), 170],
      getLineWidth: item => item.population === "mechanomics" ? 1.5 : 0.75, lineWidthUnits: "pixels", pickable: false }),
    new TextLayer<SpatialAnnotation>({ id: "annotation-labels", data: visible, getPosition: item => [item.points[0][0], item.points[0][1] * ySign], getText: item => item.name,
      getSize: 12, getColor: [255, 255, 255], background: true, getBackgroundColor: [25, 30, 32, 210], backgroundPadding: [4, 2], getPixelOffset: [12, -12],
      getTextAnchor: "start", pickable: active && mode === "edit", onClick: ({ object }) => { if (object) choose(object); return true; } }),
  ];
  const button = (label: string, icon: React.ReactNode, action: () => void, disabled = false, pressed?: boolean) =>
    <button type="button" className="icon-button" aria-label={label} title={label} disabled={disabled} aria-pressed={pressed} onClick={action}>{icon}</button>;
  const exportGeoJson = () => {
    const features = records.map(item => ({ type: "Feature", id: item.id,
      properties: { ...item, points: undefined, frame: item.frame },
      geometry: item.kind === "point" ? { type: "Point", coordinates: item.points[0] } : { type: "Polygon", coordinates: [[...item.points, item.points[0]]] } }));
    const url = URL.createObjectURL(new Blob([JSON.stringify({ type: "FeatureCollection", features }, null, 2)], { type: "application/geo+json" }));
    const a = window.document.createElement("a"); a.href = url; a.download = "mechscape-annotations.geojson"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const selectedSaved = records.find(item => item.id === draft?.id);
  const writable = !readOnly && !busy && Boolean(document);
  const nudge = (event: React.KeyboardEvent<SVGCircleElement>, index: number, point: Point) => {
    const delta: Point | null = event.key === "ArrowLeft" ? [-1, 0] : event.key === "ArrowRight" ? [1, 0] : event.key === "ArrowUp" ? [0, -1] : event.key === "ArrowDown" ? [0, 1] : null;
    if (!delta || !draft) return;
    event.preventDefault(); event.stopPropagation();
    const step = event.shiftKey ? 10 : event.altKey ? 0.1 : 1;
    const p = screen(point), next = viewport.unproject([p[0] + delta[0] * step, p[1] + delta[1] * step]);
    setDraft({ ...draft, points: moveVertex(draft.points, index, point, [next[0], next[1] / ySign]) });
  };
  const beginDrag = (event: React.PointerEvent<SVGCircleElement>, index: number) => {
    if (!draft || event.button !== 0) return;
    event.stopPropagation(); event.preventDefault(); event.currentTarget.focus();
    const svg = event.currentTarget.ownerSVGElement!;
    svg.setPointerCapture(event.pointerId);
    drag.current = { index, from: world({ clientX: event.clientX, clientY: event.clientY, currentTarget: svg }), original: clone(draft), pointer: event.pointerId };
  };
  const cancelDrag = () => { if (drag.current) setDraft(drag.current.original); drag.current = null; setDrawing([]); };
  const toolbar = button("Annotations", <Tags />, () => { if (!canLeave()) return; if (!open) onEnter?.(); setOpen(value => !value); cancel(); }, suspended || busy, open);
  const panel = active && <section className="annotation-panel" aria-label="Spatial annotations" aria-busy={busy}>
    <header><strong>Annotations</strong>{dirty && <small role="status">Unsaved</small>}{button("Reload annotations", <RotateCcw />, () => { if (canLeave()) void reload(); }, busy)}{button("Export annotations as GeoJSON", <Download />, exportGeoJson, !records.length)}{button("Close annotations", <X />, () => { if (canLeave()) { setOpen(false); cancel(); } }, busy)}</header>
    <div className="annotation-tools" role="toolbar" aria-label="Annotation tools">
      {([ ["edit", "Edit annotations", <MousePointer2 />], ["point", "Point annotation", <MapPin />], ["rectangle", "Rectangle annotation", <Square />], ["polygon", "Polygon annotation", <Pentagon />] ] as const).map(([id, label, icon]) => <span key={id}>{button(label, icon, () => { if (canLeave()) { cancel(); setMode(id); } }, !writable, mode === id)}</span>)}
      {button("Undo annotation", <Undo2 />, () => void persist(undo[undo.length - 1], "undo"), !writable || !undo.length || Boolean(draft))}
      {button("Redo annotation", <Redo2 />, () => void persist(redo[redo.length - 1], "redo"), !writable || !redo.length || Boolean(draft))}
      {mode === "polygon" && button("Finish polygon", <Check />, finishPolygon, drawing.length < 3)}
    </div>
    <small className="annotation-frame">{frame === "stage_um" ? "Stage coordinates · µm" : frame === "registered" ? "Registered tissue coordinates" : "Modality source coordinates"}{readOnly ? " · read-only" : ""}</small>
    {error && <p className="panel-error" role="alert">{error}</p>}
    {!document && !error && <p role="status">Loading annotations…</p>}
    <div className="annotation-list">{records.map(item => <div className="annotation-row" key={item.id}>
      <button className="annotation-name" aria-pressed={draft?.id === item.id} onClick={() => choose(item)} disabled={busy}><i style={{ background: item.color }} /><span>{item.name}</span>{item.locked && <Lock size={12} />}</button>
      {button(item.visible ? `Hide ${item.name}` : `Show ${item.name}`, item.visible ? <Eye /> : <EyeOff />, () => void persist(document!.annotations.map(row => row.id === item.id ? { ...row, visible: !row.visible } : row)), !writable || Boolean(draft))}
    </div>)}</div>
    {draft && <form className="annotation-form" onSubmit={event => { event.preventDefault(); if (!writable) return; void persist([...(document?.annotations ?? []).filter(item => item.id !== draft.id), draft]); }}>
      <label>Name<input aria-label="Annotation name" maxLength={200} required value={draft.name} disabled={!writable || draft.locked} onChange={event => setDraft({ ...draft, name: event.target.value })} /></label>
      <label>Notes<textarea aria-label="Annotation notes" maxLength={10000} value={draft.note} disabled={!writable || draft.locked} onChange={event => setDraft({ ...draft, note: event.target.value })} /></label>
      <div className="annotation-properties"><label>Color<input type="color" aria-label="Annotation color" value={draft.color} disabled={!writable || draft.locked} onChange={event => setDraft({ ...draft, color: event.target.value })} /></label><label><input type="checkbox" checked={draft.locked} disabled={!writable} onChange={event => setDraft({ ...draft, locked: event.target.checked })} />Locked</label></div>
      <fieldset disabled={!writable || draft.locked}><legend>Modalities</legend><label><input type="checkbox" checked={!draft.layer_ids.length} onChange={() => setDraft({ ...draft, layer_ids: [] })} />All modalities in this frame</label>
        {layerOptions.map(layer => <label key={layer.id}><input type="checkbox" checked={draft.layer_ids.includes(layer.id)} onChange={event => setDraft({ ...draft, layer_ids: event.target.checked ? [...draft.layer_ids, layer.id] : draft.layer_ids.filter(id => id !== layer.id) })} />{layer.name}</label>)}
      </fieldset>
      {members.length > 0 && <dl className="annotation-counts">{members.map(group => <div key={group.id}><dt>{group.name} · loaded</dt><dd>{group.points.length.toLocaleString()}</dd></div>)}</dl>}
      <footer>{onSelectNiches && members.some(group => group.id === "mechanomics") && button("Select niches in ROI", <MousePointer2 />, () => onSelectNiches(members.find(group => group.id === "mechanomics")!.points.map(item => item.id)), busy)}{button("Delete annotation", <Trash2 />, () => void persist(document!.annotations.filter(item => item.id !== draft.id)), !writable || draft.locked || !selectedSaved)}<button type="button" className="button quiet compact" disabled={busy} onClick={cancel}>Cancel</button><button className="button primary compact" disabled={!writable || !draft.name.trim()}>{busy ? "Saving…" : "Save"}</button></footer>
    </form>}
  </section>;
  const capture = active && writable && mode !== "edit";
  const handles = active && writable && draft && !draft.locked;
  const overlay = (capture || handles) && <svg className="annotation-gesture" style={{ pointerEvents: capture ? "auto" : "none" }} width={size.width} height={size.height} aria-label="Annotation drawing surface"
    onPointerDown={event => { if (!capture || event.button !== 0) return; event.preventDefault(); event.stopPropagation(); if (mode === "rectangle") { event.currentTarget.setPointerCapture(event.pointerId); setDrawing([world(event)]); } }}
    onPointerMove={event => {
      if (drag.current && draft) { if (event.pointerId !== drag.current.pointer) return; const point = world(event); setDraft({ ...draft, points: moveVertex(drag.current.original.points, drag.current.index, drag.current.from, point) }); }
      else if (mode === "rectangle" && drawing.length) setDrawing([drawing[0], world(event)]);
    }}
    onPointerUp={event => {
      if (drag.current && draft) { if (event.pointerId !== drag.current.pointer) return; const point = world(event); setDraft({ ...draft, points: moveVertex(drag.current.original.points, drag.current.index, drag.current.from, point) }); drag.current = null; return; }
      if (mode === "rectangle" && drawing.length) { const point = world(event); const a = screen(drawing[0]), b = screen(point); if (Math.abs(b[0] - a[0]) >= 4 && Math.abs(b[1] - a[1]) >= 4) create(rectangle(drawing[0], point), "polygon"); else setDrawing([]); }
    }}
    onPointerCancel={cancelDrag} onLostPointerCapture={event => { if (event.target === event.currentTarget && drag.current) cancelDrag(); }}
    onClick={event => { event.stopPropagation(); if (mode === "point") create([world(event)], "point"); else if (mode === "polygon" && drawing.length < 2000) setDrawing([...drawing, world(event)]); }}
    onDoubleClick={event => { event.preventDefault(); if (mode === "polygon") finishPolygon(); }}>
    {drawing.length > 0 && <polyline points={(mode === "rectangle" && drawing.length === 2 ? [...rectangle(drawing[0], drawing[1]), drawing[0]] : drawing).map(screen).map(point => point.join(",")).join(" ")} fill="none" stroke="#e5a449" strokeWidth="2" strokeDasharray="5 3" />}
    {handles && draft.points.map((point, index) => {
      const position = screen(point);
      return <circle key={index} role="button" tabIndex={0} aria-label={`Annotation vertex ${index + 1}`} cx={position[0]} cy={position[1]} r="6" className="annotation-handle"
        onPointerDown={event => beginDrag(event, index)}
        onKeyDown={event => nudge(event, index, point)} />;
    })}
    {handles && draft.kind === "polygon" && (() => { const center: Point = [draft.points.reduce((a, p) => a + p[0], 0) / draft.points.length, draft.points.reduce((a, p) => a + p[1], 0) / draft.points.length]; const p = screen(center); return <circle role="button" tabIndex={0} aria-label="Move annotation" cx={p[0]} cy={p[1]} r="7" className="annotation-handle annotation-move" onKeyDown={event => nudge(event, -1, center)} onPointerDown={event => beginDrag(event, -1)} />; })()}
  </svg>;
  return { layers: suspended ? [] : layers, toolbar, panel, overlay, active, drawing: capture, editing: Boolean(handles), canLeave };
}
