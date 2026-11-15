import { useEffect, useRef, useState } from "react";
import { api, JobStatus, PreprocessRecipe, PreprocessRun, ProjectSummary, RecipePreview } from "../../api/client";
import { RecipeEditor } from "./RecipeEditor";
import { RecipePreviewPanel } from "./RecipePreview";
import { Play, ScanSearch, X, Check, RotateCcw } from "lucide-react";
import { ParameterReview } from "./MechanicalFeatures";

export function PreprocessingPanel({summary, onChange}: {summary: ProjectSummary; onChange: () => void}) {
  const [open, setOpen] = useState(false);
  const [recipe, setRecipe] = useState<PreprocessRecipe | null>(null);
  const [preview, setPreview] = useState<RecipePreview | null>(null);
  const [source, setSource] = useState("");
  const [retention, setRetention] = useState<"managed" | "linked">("managed");
  const [runs, setRuns] = useState<PreprocessRun[]>([]);
  const [activeRun, setActiveRun] = useState<string | null>(null);
  const [jobId, setJobId] = useState("");
  const [job, setJob] = useState<JobStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reviewRun, setReviewRun] = useState<string | null>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const selectedCollections = summary.scan_collections.map(item => item.id);
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.querySelector<HTMLElement>("button")?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {event.preventDefault(); setOpen(false);}
      if (event.key !== "Tab") return;
      const elements = Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input, select, textarea, [tabindex="0"]') ?? []).filter(element => element.offsetParent !== null);
      const first = elements[0], last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) {event.preventDefault(); last?.focus();}
      if (!event.shiftKey && document.activeElement === last) {event.preventDefault(); first?.focus();}
    };
    document.addEventListener("keydown", handleKey);
    return () => {document.removeEventListener("keydown", handleKey); previous?.focus();};
  }, [open]);
  const refresh = async () => {const result = await api.preprocessingRuns(summary.key); setRuns(result.runs); setActiveRun(result.active_run);};
  useEffect(() => {
    void api.defaultRecipe().then(setRecipe).catch(cause => setError(String(cause)));
    void api.config(summary.key).then(config => setSource(String((config as any).import_scans?.base_dir ?? (config as any).build_layer?.base_dir ?? ""))).catch(cause => setError(String(cause)));
    void refresh().catch(cause => setError(String(cause)));
  }, [summary.key]);
  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    const poll = async () => {try {const value = await api.job(summary.key, jobId); if (stopped) return; setJob(value); if (!["running", "queued"].includes(value.status)) {setJobId(""); await refresh(); onChange();}} catch (cause) {if (!stopped) setError(String(cause));}};
    void poll(); const timer = window.setInterval(poll, 1000); return () => {stopped = true; window.clearInterval(timer);};
  }, [summary.key, jobId]);
  const getPreview = async (acquisitionId?: string, curveIndex?: number) => {if (!recipe) return; setBusy(true); setError(""); try {setPreview(await api.previewProjectRecipe(summary.key, {source_folder: source, recipe, selected_collection_ids: selectedCollections, acquisition_id: acquisitionId, curve_index: curveIndex}));} catch(cause) {setError(String(cause));} finally {setBusy(false);}};
  const run = async (retry?: PreprocessRun) => {
    if (!recipe || !preview) return;
    setBusy(true); setError("");
    try {const result = await api.runPreprocessing(summary.key, {source_folder: source, recipe, selected_collection_ids: selectedCollections, raw_retention: retry?.retention ?? retention, preview_recipe_hash: preview.recipe_hash, retry_run: retry?.id}); setJobId(result.job_id); setOpen(false);}
    catch(cause) {setError(String(cause));} finally {setBusy(false);}
  };
  return <section className="preprocessing-panel">
    <h3>Force-curve workflow</h3>
    <button className="button secondary" disabled={summary.read_only || !!jobId} onClick={() => setOpen(true)}><Play />Configure batch</button>
    {job && <div className="preprocessing-job"><strong>{job.status}</strong><progress max={Number(job.metrics.total ?? 1)} value={Number(job.metrics.current ?? 0)} /><span>{Number(job.metrics.current ?? 0)} curves · {Number(job.metrics.failed ?? 0)} failed{Number(job.metrics.review_required ?? 0) > 0 ? ` · ${Number(job.metrics.review_required)} review required` : ""}</span>{jobId && <button className="button quiet" onClick={() => api.cancelJob(summary.key, jobId)}>Cancel</button>}{job.error && <span className="err">{job.error}</span>}</div>}
    {runs.map(item => <div className="preprocessing-run" key={item.id}><strong>{item.recipe.name}</strong><small>{item.id} · {item.status} · {item.completed} curves · {item.failed} failed{item.review_required ? ` · ${item.review_required} review required` : ""}</small><div className="row"><button className="button quiet" disabled={summary.read_only || item.status !== "done" || !!jobId} onClick={() => setReviewRun(item.id)}><Check />Review parameters{summary.parameter_set?.run_id === item.id ? " · Active" : ""}</button><button className="button quiet" disabled={!!jobId || summary.read_only} onClick={() => {setRecipe(item.recipe); setRetention(item.retention); setPreview(null); setOpen(true);}}><RotateCcw />Review recipe</button></div></div>)}
    {(activeRun || summary.parameter_set) && <button className="button quiet" disabled={summary.read_only || !!jobId} onClick={async () => {try {await api.activatePreprocessing(summary.key, "original"); await refresh(); onChange();} catch(cause) {setError(String(cause));}}}>Restore imported measurements</button>}
    {reviewRun && <ParameterReview summary={summary} runId={reviewRun} onClose={() => setReviewRun(null)} onPublished={setJobId} />}
    {error && <div className="err" role="alert">{error}</div>}
    {open && <div className="recipe-modal-backdrop"><div ref={dialog} className="recipe-modal" role="dialog" aria-modal="true" aria-label="Force-curve workflow"><header><h2>Force-curve workflow</h2><button className="icon-button" aria-label="Close workflow" onClick={() => setOpen(false)}><X /></button></header><div className="recipe-modal-body"><label className="recipe-field"><span>Raw source folder</span><input value={source} onChange={e => {setSource(e.target.value); setPreview(null);}} /></label>{recipe && <RecipeEditor recipe={recipe} onChange={value => {setRecipe(value); setPreview(null);}} />}<label className="recipe-field"><span>Raw storage</span><select value={retention} onChange={e => setRetention(e.target.value as "managed" | "linked")}><option value="managed">Managed copy</option><option value="linked">Link source files</option></select></label>{preview && <RecipePreviewPanel preview={preview} onInspect={getPreview} busy={busy} />}{error && <div className="import-alert error">{error}</div>}</div><footer className="import-footer"><button className="button secondary" disabled={busy} onClick={() => getPreview()}><ScanSearch />{busy ? "Working..." : "Preview"}</button><button className="button primary" disabled={busy || !preview || preview.blockers.length > 0 || !preview.examples.some(e => e.result.status === "done")} onClick={() => run()}><Play />Run batch</button>{runs.filter(r => r.failed > 0 && JSON.stringify(r.recipe) === JSON.stringify(recipe)).map(r => <button key={r.id} className="button secondary" disabled={busy || !preview || preview.blockers.length > 0} onClick={() => run(r)}>Retry failed · {r.failed}</button>)}</footer></div></div>}
  </section>;
}
