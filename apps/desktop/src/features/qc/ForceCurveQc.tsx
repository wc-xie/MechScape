import { PointerEvent, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, Hand, LassoSelect, ListFilter, Maximize2, MousePointer2, RefreshCw, RotateCcw, ScanSearch, ScatterChart, ShieldCheck, SquareDashed, X, ZoomIn, ZoomOut } from "lucide-react";
import { api, FeatureQuality, FeatureReference, ForceQcPreview, ForceQcRequest, ForceQcReview, ProjectSummary, SelectionGroup } from "../../api/client";
import { pointInPolygon, SelectionMode } from "../canvas/Canvas";
import { featureReference } from "../preprocessing/MechanicalFeatures";

const REASONS = { statistical_outlier: "Statistical outlier", poor_fit: "Poor fit", glass_background: "Glass / background", no_contact: "No contact", other: "Other" };
const ALL_QUALITY: FeatureQuality[] = ["accepted", "review_required", "not_assessed", "failed", "missing", "not_applicable"];

export function ForceCurveQc({ summary, channel, collectionId, groups, reviews, selection, onSelection, onInspect, onChange }: {
  summary: ProjectSummary; channel: string; collectionId: string; groups: SelectionGroup[]; reviews: ForceQcReview[];
  selection: Set<string>; onSelection: (ids: string[], mode: SelectionMode) => void;
  onInspect: (id: string, reference?: FeatureReference) => void; onChange: () => void;
}) {
  const [mode, setMode] = useState<"outlier" | "pca" | null>(null);
  const excluded = new Set(groups.filter(group => group.excluded).flatMap(group => group.niche_ids));
  return <section className="panel-section force-qc-entry">
    <div className="section-title"><h3><ShieldCheck />Force-curve QC</h3><small>{excluded.size} excluded</small></div>
    <div className="qc-entry-actions"><button className="button secondary compact" disabled={!summary.channels.length} onClick={() => setMode("outlier")}><ListFilter />Outliers</button><button className="button secondary compact" disabled={!summary.channels.length} onClick={() => setMode("pca")}><ScatterChart />PCA review</button></div>
    {mode && createPortal(<QcDialog summary={summary} channel={channel} collectionId={collectionId} groups={groups} reviews={reviews}
      selection={selection} onSelection={onSelection} onInspect={onInspect} onChange={onChange} initialMode={mode} onClose={() => setMode(null)} />, document.body)}
  </section>;
}

function QcDialog({ summary, channel, collectionId, groups, reviews, selection, onSelection, onInspect, onChange, initialMode, onClose }: {
  summary: ProjectSummary; channel: string; collectionId: string; groups: SelectionGroup[]; reviews: ForceQcReview[];
  selection: Set<string>; onSelection: (ids: string[], mode: SelectionMode) => void;
  onInspect: (id: string, reference?: FeatureReference) => void; onChange: () => void; initialMode: "outlier" | "pca"; onClose: () => void;
}) {
  const [mode, setMode] = useState(initialMode);
  const [sourceId, setSourceId] = useState(summary.parameter_set?.id ?? "");
  const [catalog, setCatalog] = useState(summary.parameter_set ? [summary.parameter_set] : []);
  const [collection, setCollection] = useState(collectionId || summary.scan_collections[0]?.id || "");
  const [population, setPopulation] = useState("collection");
  const [scopeIds, setScopeIds] = useState<string[]>([]);
  const [frequency, setFrequency] = useState(summary.scan_collections[0]?.frequencies_hz[0]);
  const [chosen, setChosen] = useState<string[]>([channel]);
  const [method, setMethod] = useState<ForceQcRequest["method"]>("mad");
  const [threshold, setThreshold] = useState(3.5);
  const [tail, setTail] = useState<ForceQcRequest["tail"]>("both");
  const [lower, setLower] = useState("");
  const [upper, setUpper] = useState("");
  const [scaling, setScaling] = useState<ForceQcRequest["scaling"]>("robust");
  const [missingPolicy, setMissingPolicy] = useState<ForceQcRequest["missing_policy"]>("median");
  const [preview, setPreview] = useState<ForceQcPreview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [reason, setReason] = useState(initialMode === "outlier" ? "statistical_outlier" : "poor_fit");
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const version = useRef(0);
  const dialog = useRef<HTMLDivElement>(null);
  const source = catalog.find(set => set.id === sourceId);
  const activeCollection = summary.scan_collections.find(item => item.id === collection);
  const available = source ? source.features.filter(item => !collection || item.collection_ids.includes(collection))
    .map(item => ({id: item.id, label: item.label, unit: item.unit, role: item.role}))
    : (activeCollection ? [...new Set([...activeCollection.channels, ...activeCollection.dynamic_channels])] : summary.channels)
      .filter(id => !id.startsWith("mechanomics.")).map(id => ({id, label: summary.channel_specs.find(spec => spec.quantity === id)?.label ?? id.replaceAll("_", " "), unit: summary.channel_specs.find(spec => spec.quantity === id)?.unit ?? "", role: "measurement"}));
  useEffect(() => { let stopped = false; api.featureSets(summary.key).then(value => { if (!stopped) setCatalog(value.sets); }).catch(cause => { if (!stopped) setError(String(cause)); }); return () => { stopped = true; }; }, [summary.key]);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.querySelector<HTMLElement>("button")?.focus();
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); onClose(); }
      if (event.key !== "Tab") return;
      const controls = Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea, [tabindex="0"]') ?? []).filter(el => el.offsetParent !== null);
      const first = controls[0], last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", key);
    return () => { version.current++; document.removeEventListener("keydown", key); previous?.focus(); };
  }, []);
  useEffect(() => {
    const recommended = available.filter(item => item.role === "diagnostic" || (item.role === "measurement" && !item.label.includes("Hz"))).slice(0, 8).map(item => item.id);
    setChosen(mode === "outlier" ? [available.some(item => item.id === channel) ? channel : available[0]?.id].filter(Boolean) : recommended);
    setReason(mode === "outlier" ? "statistical_outlier" : "poor_fit");
  }, [mode, sourceId, collection]);
  const dependent = chosen.some(id => summary.channel_specs.find(spec => spec.quantity === id)?.frequency_dependent);
  const request: ForceQcRequest = {mode, method, threshold, tail, lower: lower.trim() ? Number(lower) : undefined, upper: upper.trim() ? Number(upper) : undefined,
    scaling, missing_policy: missingPolicy, query: {feature_refs: source ? chosen.map(id => featureReference(source, id)) : [], channels: source ? [] : chosen,
      collection_id: collection, site_ids: population === "selection" ? scopeIds : undefined, quality: ALL_QUALITY, frequency_hz: dependent ? frequency : undefined}};
  const requestJson = JSON.stringify(request);
  useEffect(() => { version.current++; setPreview(null); setSelected(new Set()); setBusy(false); setError(""); }, [requestJson, groups]);
  const rangeValid = method !== "range" || ((lower.trim() || upper.trim()) && (!lower.trim() || Number.isFinite(Number(lower))) && (!upper.trim() || Number.isFinite(Number(upper))) && (!lower.trim() || !upper.trim() || Number(lower) < Number(upper)));
  const valid = chosen.length >= (mode === "pca" ? 2 : 1) && Number.isFinite(threshold) && threshold > 0 && threshold <= 100 && rangeValid && (!dependent || frequency !== undefined) && (population !== "selection" || scopeIds.length > 0);
  const select = (ids: string[], action: SelectionMode = "replace") => {
    setSelected(current => { const next = action === "replace" ? new Set<string>() : new Set(current); ids.forEach(id => action === "subtract" ? next.delete(id) : next.add(id)); return next; });
    onSelection(ids, action);
  };
  const runPreview = async () => {
    const sequence = ++version.current; setBusy(true); setError(""); setMessage(""); setPreview(null); setSelected(new Set());
    try {
      const value = await api.previewForceQc(summary.key, request);
      if (sequence !== version.current) return;
      setPreview(value);
      select(mode === "outlier" ? value.candidate_ids : value.reviewable_ids.filter(id => selection.has(id)));
    } catch (cause) { if (sequence === version.current) setError(String(cause)); }
    finally { if (sequence === version.current) setBusy(false); }
  };
  const exclude = async () => {
    if (!preview) return;
    setBusy(true); setError("");
    try {
      await api.excludeForceQc(summary.key, {request, preview_hash: preview.preview_hash, niche_ids: [...selected].sort(), classification: reason, note, name});
      setMessage(`${selected.size} ${selected.size === 1 ? "point" : "points"} excluded. Raw curves and saved fits retained.`);
      setPreview(null); select([]); onChange();
    } catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };
  const shown = preview?.points.filter(point => mode === "outlier" || selected.has(point.niche_id)) ?? [];
  const inspect = (id: string) => {onInspect(id, source ? featureReference(source, chosen.includes(channel) ? channel : chosen[0]) : undefined); onClose();};
  return <div className="modal-backdrop"><div ref={dialog} className="force-qc-dialog" role="dialog" aria-modal="true" aria-labelledby="force-qc-title">
    <header><h2 id="force-qc-title"><ShieldCheck />Force-curve QC</h2><button className="icon-button" aria-label="Close force-curve QC" onClick={onClose}><X /></button></header>
    <div className="force-qc-content">
      <section className="force-qc-config">
        <div className="segmented qc-mode"><button className={mode === "outlier" ? "active" : ""} onClick={() => setMode("outlier")}><ListFilter />Outliers</button><button className={mode === "pca" ? "active" : ""} onClick={() => setMode("pca")}><ScatterChart />PCA review</button></div>
        <label>Parameter source<select aria-label="QC parameter source" value={sourceId} onChange={event => setSourceId(event.target.value)}><option value="">Legacy active table</option>{catalog.map(set => <option key={set.id} value={set.id}>{set.name}</option>)}</select></label>
        {summary.scan_collections.length > 0 && <label>Collection<select aria-label="QC collection" value={collection} onChange={event => setCollection(event.target.value)}>{summary.scan_collections.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>}
        <label>Population<select aria-label="QC population" value={population} onChange={event => {setPopulation(event.target.value); if (event.target.value === "selection") setScopeIds([...selection].sort());}}><option value="collection">Collection</option><option value="selection">Selected population ({population === "selection" ? scopeIds.length : selection.size})</option></select></label>
        {mode === "outlier" ? <><label>Parameter<select aria-label="QC parameter" value={chosen[0] ?? ""} onChange={event => setChosen([event.target.value])}>{available.map(item => <option key={item.id} value={item.id}>{item.label} ({item.unit})</option>)}</select></label>
          <label>Rule<select aria-label="Outlier rule" value={method} onChange={event => {setMethod(event.target.value as ForceQcRequest["method"]); if (event.target.value === "iqr") setThreshold(1.5); if (event.target.value === "mad") setThreshold(3.5);}}><option value="mad">Median absolute deviation</option><option value="iqr">Interquartile range</option><option value="range">Manual valid range</option><option value="status">Failed / review-required fits</option></select></label>
          {["mad", "iqr"].includes(method) && <><label>{method === "mad" ? "MAD multiplier" : "IQR multiplier"}<input aria-label="Outlier multiplier" type="number" min="0.1" max="100" step="0.5" value={threshold} onChange={event => setThreshold(Number(event.target.value))} /></label><label>Tail<select aria-label="Outlier tail" value={tail} onChange={event => setTail(event.target.value as ForceQcRequest["tail"])}><option value="both">Both tails</option><option value="low">Low values</option><option value="high">High values</option></select></label></>}
          {method === "range" && <div className="qc-range"><label>Lower valid value<input aria-label="Lower valid value" type="number" step="any" value={lower} onChange={event => setLower(event.target.value)} /></label><label>Upper valid value<input aria-label="Upper valid value" type="number" step="any" value={upper} onChange={event => setUpper(event.target.value)} /></label></div>}
        </> : <><fieldset><legend>PCA parameters ({chosen.length}/32)</legend><div className="qc-feature-options">{available.map(item => <label key={item.id}><input type="checkbox" checked={chosen.includes(item.id)} onChange={event => setChosen(event.target.checked ? [...chosen, item.id].slice(0, 32) : chosen.filter(id => id !== item.id))} /><span>{item.label}<small>{item.unit} · {item.role}</small></span></label>)}</div></fieldset><label>Scaling<select aria-label="QC scaling" value={scaling} onChange={event => setScaling(event.target.value as ForceQcRequest["scaling"])}><option value="robust">Median / IQR</option><option value="standard">Mean / standard deviation</option></select></label><label>Missing values<select aria-label="QC missing values" value={missingPolicy} onChange={event => setMissingPolicy(event.target.value as ForceQcRequest["missing_policy"])}><option value="median">Median imputation (exploratory)</option><option value="complete_cases">Complete cases</option></select></label></>}
        {dependent && <label>Frequency<select aria-label="QC frequency" value={frequency} onChange={event => setFrequency(Number(event.target.value))}>{activeCollection?.frequencies_hz.map(value => <option key={value} value={value}>{value} Hz</option>)}</select></label>}
        <button className="button primary" disabled={busy || !valid} onClick={runPreview}>{busy ? <RefreshCw className="spin" /> : <ScanSearch />}{busy ? "Working" : mode === "pca" ? "Run QC PCA" : "Preview candidates"}</button>
        {mode === "pca" && <div className="notice compact-notice">PCA separation is not a glass or contact diagnosis. Missing/failed fits remain reviewable; entirely unmeasured points are not imputed into the plot.</div>}
        {source && !source.features.some(item => item.role === "diagnostic") && mode === "pca" && <div className="notice compact-notice">This set has no fit diagnostics. Diagnostics can be included when publishing workflow parameters.</div>}
      </section>
      <section className="force-qc-result">
        {error && <div className="panel-error" role="alert">{error}</div>}{message && <div className="notice compact-notice" role="status">{message}</div>}
        {!preview && !busy && <div className="qc-empty"><ShieldCheck /><strong>No active QC preview</strong></div>}
        {preview && <><div className="qc-population"><strong>{preview.population.toLocaleString()} points reviewed</strong><span>{mode === "outlier" ? `${preview.candidate_ids.length} candidates · ${preview.missing} nonfinite` : `${preview.scores?.length} projected · ${preview.unprojected_ids.length} unprojected`}</span><code title={preview.preview_hash}>Input {preview.preview_hash.slice(0, 12)}</code></div>
          {preview.warnings.map(warning => <div className="notice compact-notice" key={warning}>{warning}</div>)}
          {mode === "outlier" ? <div className="qc-bounds">{method === "status" ? "Quality rule: failed / review required" : `Valid interval: ${format(preview.thresholds.lower, "Unbounded")} - ${format(preview.thresholds.upper, "Unbounded")} ${preview.features[0]?.unit}`}<button className="button quiet compact" onClick={() => select(preview.candidate_ids)}>Select candidates</button></div> : <><QcProjection preview={preview} selected={selected} onSelection={select} />{preview.unprojected_ids.length > 0 && <button className="button secondary compact" onClick={() => select(preview.unprojected_ids)}><ListFilter />Select unprojected ({preview.unprojected_ids.length})</button>}<details><summary>PCA loadings</summary><table className="data-table"><thead><tr><th>Parameter</th><th>PC1</th><th>PC2</th></tr></thead><tbody>{preview.loadings?.map(item => <tr key={item.id}><td>{item.label}</td><td>{format(item.values[0])}</td><td>{format(item.values[1])}</td></tr>)}</tbody></table></details></>}
          <div className="qc-selected"><strong>{selected.size} selected for review</strong><button className="button quiet compact" onClick={() => select([])}>Clear selection</button></div>
          <div className="qc-table"><table className="data-table"><thead><tr><th aria-label="Review selection" /><th>Niche</th>{preview.features.slice(0, 4).map(item => <th key={item.id}>{item.label} ({item.unit})</th>)}<th>Missing</th><th>Quality</th></tr></thead><tbody>{shown.slice(0, 200).map(point => <tr key={point.niche_id}><td><input type="checkbox" aria-label={`Review ${point.niche_id}`} checked={selected.has(point.niche_id)} onChange={event => select([point.niche_id], event.target.checked ? "add" : "subtract")} /></td><td><button className="observation-link" title="Inspect saved fit and raw curves" onClick={() => inspect(point.niche_id)}>{point.niche_id}</button></td>{point.values.slice(0, 4).map((value, i) => <td key={i}>{format(value)}</td>)}<td>{point.missing_count}</td><td>{[...new Set(point.quality)].join(", ").replaceAll("_", " ")}</td></tr>)}</tbody></table>{shown.length > 200 && <small>Showing 200 of {shown.length} review rows.</small>}</div>
          <div className="qc-decision"><label>Exclusion reason<select aria-label="QC exclusion reason" value={reason} onChange={event => setReason(event.target.value)}>{Object.entries(REASONS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label><label>Group name<input aria-label="QC group name" value={name} onChange={event => setName(event.target.value)} placeholder={REASONS[reason as keyof typeof REASONS]} /></label><label className="qc-note">Review note<textarea aria-label="QC review note" value={note} onChange={event => setNote(event.target.value)} /></label><button className="button primary" disabled={busy || !selected.size || summary.read_only || (reason === "other" && !note.trim())} onClick={exclude}><Check />Exclude selected ({selected.size})</button></div>
        </>}
        <section className="qc-history"><h3>Saved QC decisions</h3>{!reviews.length && <span>No saved decisions</span>}{[...reviews].reverse().map(review => { const group = groups.find(item => item.id === review.group_id); return <article key={review.id}><div><strong>{review.name}</strong><small>{REASONS[review.classification as keyof typeof REASONS]} · {review.niche_ids.length} points · {!group ? "Group unavailable" : group.excluded ? "Excluded" : "Restored"}</small><code title={review.preview_hash}>{review.preview_hash.slice(0, 12)}</code><details><summary>Decision record</summary><p>{review.note || "No review note"}</p><small>{new Date(review.created_at).toLocaleString()} · {review.request.mode === "pca" ? `${review.request.scaling} PCA / ${review.request.missing_policy.replaceAll("_", " ")}` : `${review.request.method.toUpperCase()} / ${review.request.tail} tails`}</small><code>{review.input_path}</code></details></div><button className="button secondary compact" disabled={busy || summary.read_only || !group} onClick={async () => {setBusy(true); try {await api.updateGroup(summary.key, review.group_id, {excluded: !group!.excluded}); setMessage(group!.excluded ? "Points restored; saved QC evidence retained." : "QC exclusion reactivated."); onChange();} catch(cause) {setError(String(cause));} finally {setBusy(false);}}}><RotateCcw />{group?.excluded ? "Restore" : "Re-exclude"}</button></article>; })}</section>
      </section>
    </div>
    <footer><span>Exclusion preserves raw curves and fitted values.</span><button className="button secondary" onClick={onClose}>Done</button></footer>
  </div></div>;
}

function QcProjection({ preview, selected, onSelection }: {preview: ForceQcPreview; selected: Set<string>; onSelection: (ids: string[], mode?: SelectionMode) => void}) {
  const [tool, setTool] = useState<"click" | "rectangle" | "lasso" | "pan">("rectangle");
  const [path, setPath] = useState<Array<[number, number]>>([]);
  const gesture = useRef<{points: Array<[number, number]>; action: SelectionMode; startView: number[]} | null>(null);
  const [view, setView] = useState([0, 0, 540, 360]);
  const scores = preview.scores ?? [];
  const xs = scores.map(item => item.values[0]), ys = scores.map(item => item.values[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const points = scores.map(item => ({id: item.niche_id, xy: [42 + (item.values[0] - minX) / (maxX - minX || 1) * 480, 18 + (maxY - item.values[1]) / (maxY - minY || 1) * 312] as [number, number]}));
  const locate = (event: PointerEvent<SVGSVGElement>) => {const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(event.currentTarget.getScreenCTM()!.inverse()); return [point.x, point.y] as [number, number];};
  const zoom = (factor: number) => setView(([x, y, w, h]) => w * factor < 10 || w * factor > 2160 ? [x, y, w, h] : [x + w * (1 - factor) / 2, y + h * (1 - factor) / 2, w * factor, h * factor]);
  useEffect(() => {setView([0, 0, 540, 360]); setPath([]); gesture.current = null;}, [preview.preview_hash]);
  return <div className="qc-projection"><div className="qc-plot-toolbar" role="toolbar" aria-label="QC PCA selection tools">
    {([{id: "click", label: "Select PCA point", Icon: MousePointer2}, {id: "rectangle", label: "Rectangle PCA selection", Icon: SquareDashed}, {id: "lasso", label: "Lasso PCA selection", Icon: LassoSelect}, {id: "pan", label: "Pan PCA", Icon: Hand}] as const).map(({id, label, Icon}) => <button key={id} className={`icon-button ${tool === id ? "active" : ""}`} title={label} aria-label={label} aria-pressed={tool === id} onClick={() => setTool(id)}><Icon /></button>)}
    <button className="icon-button" title="Zoom in PCA" aria-label="Zoom in PCA" onClick={() => zoom(.7)}><ZoomIn /></button><button className="icon-button" title="Zoom out PCA" aria-label="Zoom out PCA" onClick={() => zoom(1 / .7)}><ZoomOut /></button><button className="icon-button" title="Fit PCA" aria-label="Fit PCA" onClick={() => setView([0, 0, 540, 360])}><Maximize2 /></button>
    <small>PC1 {((preview.explained_variance_ratio?.[0] ?? 0) * 100).toFixed(1)}% · PC2 {((preview.explained_variance_ratio?.[1] ?? 0) * 100).toFixed(1)}%</small>
  </div><svg className={`qc-pca-plot tool-${tool}`} viewBox={view.join(" ")} role="group" aria-label="QC PCA projection" tabIndex={0}
    onKeyDown={event => {if (event.key === "Escape") {event.stopPropagation(); gesture.current = null; setPath([]);}}}
    onPointerDown={event => {if (tool === "click" || event.button !== 0) return; const point = locate(event); gesture.current = {points: [point], action: event.altKey ? "subtract" : event.shiftKey ? "add" : "replace", startView: view}; setPath([point]); event.currentTarget.setPointerCapture(event.pointerId);}}
    onPointerMove={event => {const current = gesture.current; if (!current) return; const point = locate(event); if (tool === "pan") {const [x, y, w, h] = view; setView([x + current.points[0][0] - point[0], y + current.points[0][1] - point[1], w, h]); return;} current.points = tool === "rectangle" ? [current.points[0], point] : [...current.points, point]; setPath([...current.points]);}}
    onPointerCancel={() => {gesture.current = null; setPath([]);}}
    onPointerUp={event => {const current = gesture.current; if (!current) return; gesture.current = null; setPath([]); if (tool === "pan") return; const end = locate(event), start = current.points[0]; const ids = points.filter(item => tool === "rectangle" ? item.xy[0] >= Math.min(start[0], end[0]) && item.xy[0] <= Math.max(start[0], end[0]) && item.xy[1] >= Math.min(start[1], end[1]) && item.xy[1] <= Math.max(start[1], end[1]) : current.points.length > 2 && pointInPolygon(item.xy, current.points)).map(item => item.id); onSelection(ids, current.action);}}>
    <line x1="42" y1="330" x2="522" y2="330" /><line x1="42" y1="18" x2="42" y2="330" />
    {points.map(point => <circle key={point.id} cx={point.xy[0]} cy={point.xy[1]} r={(selected.has(point.id) ? 4 : 2.5) * view[2] / 540} className={selected.has(point.id) ? "selected" : ""} role={tool === "click" ? "button" : undefined} tabIndex={tool === "click" ? 0 : -1} aria-label={`QC niche ${point.id}`} onKeyDown={event => {if (["Enter", " "].includes(event.key)) {event.preventDefault(); onSelection([point.id], event.altKey ? "subtract" : event.shiftKey ? "add" : "replace");}}} onClick={event => {if (tool === "click") onSelection([point.id], event.altKey ? "subtract" : event.shiftKey ? "add" : "replace");}}><title>{point.id}</title></circle>)}
    {path.length > 1 && tool === "rectangle" && <rect className="qc-gesture" x={Math.min(path[0][0], path[1][0])} y={Math.min(path[0][1], path[1][1])} width={Math.abs(path[1][0] - path[0][0])} height={Math.abs(path[1][1] - path[0][1])} />}
    {path.length > 1 && tool === "lasso" && <polygon className="qc-gesture" points={path.map(point => point.join(",")).join(" ")} />}
    <text x="282" y="354" textAnchor="middle">PC1</text><text x="13" y="174" transform="rotate(-90 13 174)" textAnchor="middle">PC2</text>
  </svg></div>;
}

function format(value: number | null | undefined, missing = "Missing") { return value == null ? missing : Math.abs(value) >= 1000 || (Math.abs(value) > 0 && Math.abs(value) < .01) ? value.toExponential(3) : value.toFixed(4); }
