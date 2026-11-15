import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Eye, RefreshCw, X } from "lucide-react";
import { MechanicalFeature, MechanicalFeatureSet, ParameterPreview, ProjectSummary, api } from "../../api/client";

export function featureContext(feature: MechanicalFeature) {
  return [feature.model.replaceAll("_", " "), feature.control_mode.replaceAll("_", " "),
    feature.model ? `Pause ${feature.occurrence + 1}` : "", feature.frequency_hz !== null ? `${feature.frequency_hz} Hz` : ""].filter(Boolean).join(" · ");
}

export function featureReference(set: MechanicalFeatureSet, id: string) {
  return { feature_set_id: set.id, feature_set_hash: set.content_hash, feature_id: id };
}

export function MechanicalFeatureBrowser({ summary, collectionId, query, channel, onChannel, onRefresh }: {
  summary: ProjectSummary; collectionId: string; query: string; channel: string;
  onChannel: (id: string) => void; onRefresh: () => void;
}) {
  const [catalog, setCatalog] = useState<{ sets: MechanicalFeatureSet[]; active_set_id: string | null; revision: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let stopped = false;
    api.featureSets(summary.key).then(value => { if (!stopped) setCatalog(value); }).catch(cause => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [summary]);
  const features = (summary.parameter_set?.features ?? []).filter(feature =>
    (!collectionId || feature.collection_ids.includes(collectionId)) &&
    `${feature.label} ${feature.family} ${featureContext(feature)} ${feature.unit}`.toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true }));
  const familyOrder = ["Elastic response", "Creep", "Relaxation", "Adhesion", "Dynamic response", "Fit quality", "Acquisition and calibration"];
  const families = [...new Set(features.map(feature => feature.family))].sort((a, b) => familyOrder.indexOf(a) - familyOrder.indexOf(b));
  const choose = async (id: string) => {
    if (!catalog) return;
    setBusy(true); setError("");
    try {
      await api.activateParameterSet(summary.key, id || null, catalog.revision);
      const selected = catalog.sets.find(item => item.id === id);
      const next = selected?.features.find(item => item.role === "measurement");
      if (next) onChannel(next.id);
      await onRefresh();
    } catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };
  return <section className="panel-section mechanical-features">
    <label className="parameter-set-select">Parameter set<select aria-label="Parameter set" value={catalog?.active_set_id ?? ""} disabled={busy || summary.read_only} onChange={event => void choose(event.target.value)}>
      <option value="">Legacy active table</option>
      {catalog?.sets.map(set => <option key={set.id} value={set.id}>{set.name} · {set.id.slice(0, 6)}</option>)}
    </select></label>
    {error && <div className="panel-error" role="alert">{error}</div>}
    {families.map(family => <details key={family} className="feature-family" open={family !== "Fit quality" && family !== "Acquisition and calibration"}>
      <summary><ChevronDown /><strong>{family}</strong><small>{features.filter(item => item.family === family).length}</small></summary>
      <div className="channel-list">{features.filter(item => item.family === family).map(feature => <button key={feature.id} className={channel === feature.id ? "selected" : ""} onClick={() => onChannel(feature.id)} title={`${feature.label} (${feature.unit}) · ${featureContext(feature)}`}>
        <span className="feature-entry"><strong>{feature.label}</strong><small>{featureContext(feature) || feature.role}</small><small>{feature.coverage.finite ?? 0} finite · {feature.coverage.accepted ?? 0} accepted</small></span><small>{feature.unit}</small>
      </button>)}</div>
    </details>)}
    {summary.parameter_set && !features.length && <div className="form-empty">No matching parameters in this collection.</div>}
  </section>;
}

export function ParameterReview({ summary, runId, onClose, onPublished }: {
  summary: ProjectSummary; runId: string; onClose: () => void; onPublished: (jobId: string) => void;
}) {
  const [preview, setPreview] = useState<ParameterPreview | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let stopped = false;
    api.previewParameters(summary.key, runId).then(value => {
      if (stopped) return;
      setPreview(value); setChosen(new Set(value.features.filter(feature => feature.role === "measurement").map(feature => feature.id)));
      setName(`${summary.sample_id} · ${runId.slice(0, 6)}`);
    }).catch(cause => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [runId, summary.key]);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const handle = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onClose();
      if (event.key !== "Tab") return;
      const controls = Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled)') ?? []);
      const first = controls[0], last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", handle);
    return () => { document.removeEventListener("keydown", handle); previous?.focus(); };
  }, [busy, onClose]);
  const publish = async (activate: boolean) => {
    if (!preview) return;
    setBusy(true); setError("");
    try {
      const result = await api.publishParameters(summary.key, { run_id: runId, name, feature_ids: [...chosen],
        expected_revision: preview.revision, preview_hash: preview.content_hash, activate });
      onPublished(result.job_id); onClose();
    } catch (cause) { setError(String(cause)); setBusy(false); }
  };
  return <div className="modal-backdrop"><div className="parameter-review" ref={dialog} role="dialog" aria-modal="true" aria-labelledby="parameter-review-title">
    <header><h2 id="parameter-review-title"><Eye />Review parameters</h2><button className="icon-button" aria-label="Close parameter review" disabled={busy} onClick={onClose}><X /></button></header>
    <div className="parameter-review-body">
      <label className="recipe-field"><span>Parameter set name</span><input value={name} onChange={event => setName(event.target.value)} /></label>
      {!preview && !error && <div className="loading-row"><RefreshCw className="spin" />Reading saved fits</div>}
      {preview && <><div className="parameter-review-meta"><span>{preview.n_sites.toLocaleString()} niches</span><span>{chosen.size} outputs</span><code>Run {runId}</code></div>
        <div className="data-table-wrap"><table className="data-table parameter-review-table"><thead><tr><th>Output</th><th>Context</th><th>Unit</th><th>Finite</th><th>Accepted</th><th>Review</th><th>Not assessed</th><th>Failed</th></tr></thead>
          <tbody>{preview.features.map(feature => <tr key={feature.id}><td><label><input type="checkbox" checked={chosen.has(feature.id)} onChange={event => setChosen(current => { const next = new Set(current); if (event.target.checked) next.add(feature.id); else next.delete(feature.id); return next; })} /><span><strong>{feature.label}</strong><small>{feature.family}</small></span></label></td>
            <td>{featureContext(feature) || feature.role}</td><td>{feature.unit}</td><td>{feature.coverage.finite}</td><td>{feature.coverage.accepted}</td><td>{feature.coverage.review_required}</td><td>{feature.coverage.not_assessed}</td><td>{feature.coverage.failed}</td></tr>)}</tbody>
        </table></div></>}
      {error && <div className="panel-error" role="alert">{error}</div>}
    </div>
    <footer><button className="button secondary" disabled={busy || !preview || !chosen.size || summary.read_only} onClick={() => void publish(false)}>Publish inactive</button><button className="button primary" disabled={busy || !preview || !chosen.size || summary.read_only} onClick={() => void publish(true)}><Check />Use in Explore</button></footer>
  </div></div>;
}
