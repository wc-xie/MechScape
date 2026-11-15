import { useEffect, useRef, useState } from "react";
import { FlaskConical, FolderOpen, Search, X } from "lucide-react";
import { api, ModalityLayer, ScilsInspection, SpatialFeatureValues } from "../../api/client";
import { FileBrowser } from "../fs/FileBrowser";
import { spatialSourceUnit } from "./spatialPointLayers";

export function ScilsDialog({projectKey, layer, initialPath = "", readOnly, onClose, onImported}: {
  projectKey: string; layer: ModalityLayer | null; initialPath?: string; readOnly: boolean;
  onClose: () => void; onImported: (layerId: string) => Promise<void>;
}) {
  const [path, setPath] = useState(initialPath);
  const [inspection, setInspection] = useState<ScilsInspection | null>(null);
  const [mz, setMz] = useState(String(layer?.metadata.mz_min ?? ""));
  const [ppm, setPpm] = useState(10);
  const [result, setResult] = useState<SpatialFeatureValues | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [jobId, setJobId] = useState("");
  const [status, setStatus] = useState("");
  const [picker, setPicker] = useState(false);
  const callbacks = useRef({onClose, onImported});
  callbacks.current = {onClose, onImported};
  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let polling = false;
    const poll = async () => {
      if (polling || stopped) return;
      polling = true;
      try {
        const job = await api.job(projectKey, jobId);
        if (stopped) return;
        setStatus(job.status);
        if (job.status === "done") {
          stopped = true;
          setJobId("");
          try {
            await callbacks.current.onImported(String(job.metrics.layer_id));
            callbacks.current.onClose();
          } catch (cause) {setError(String(cause));}
        } else if (job.status === "failed" || job.status === "cancelled") {
          setError(job.error || `Import ${job.status}`); setJobId("");
        }
      } catch (cause) { if (!stopped) setError(String(cause)); }
      finally { polling = false; }
    };
    void poll(); const timer = window.setInterval(poll, 800);
    return () => {stopped = true; window.clearInterval(timer);};
  }, [jobId, projectKey]);
  const inspect = async (source = path) => {
    setBusy(true); setError(""); setInspection(null);
    try {setInspection(await api.inspectScils(projectKey, source));}
    catch (cause) {setError(String(cause));}
    finally {setBusy(false);}
  };
  const search = async () => {
    if (!layer) return;
    setBusy(true); setError(""); setResult(null);
    try {setResult(await api.ionValues(projectKey, layer.id, mz, ppm));}
    catch (cause) {setError(String(cause));}
    finally {setBusy(false);}
  };
  const spots = result?.spots ?? [];
  const xs = spots.map(spot => spot.x); const ys = spots.map(spot => spot.y);
  const minX = Math.min(...xs); const minY = Math.min(...ys);
  const spanX = Math.max(...xs) - minX || 1; const spanY = Math.max(...ys) - minY || 1;
  const values = spots.map(spot => spot.value).sort((a, b) => a - b);
  const high = values[Math.floor(values.length * .98)] || 1;
  const colors = ["#00204c", "#414d6b", "#7d8176", "#b7ab69", "#fee838"];
  if (picker) return <FileBrowser mode="csv" onClose={() => setPicker(false)} onPick={value => {setPath(value); setPicker(false); void inspect(value);}} />;
  return <div className="modal-backdrop"><section className="st-dialog" role="dialog" aria-modal="true" aria-labelledby="scils-title">
    <header><div><span className="eyebrow">Spatial metabolomics</span><h2 id="scils-title"><FlaskConical />{layer?.name ?? "Import SCiLS CSV"}</h2></div><button className="icon-button" aria-label="Close" title="Close" disabled={!!jobId} onClick={onClose}><X /></button></header>
    {layer ? <>
      <div className="st-summary"><span>{Number(layer.metadata.n_spots).toLocaleString()} spots</span><span>{Number(layer.metadata.n_features).toLocaleString()} m/z features</span><span>{String(layer.metadata.normalization)}</span><span>{spatialSourceUnit(layer)}</span></div>
      <form className="st-gene-search" onSubmit={event => {event.preventDefault(); void search();}}><label>m/z<input type="number" min="0" step="any" value={mz} onChange={event => setMz(event.target.value)} /></label><label>Tolerance (ppm)<input type="number" min="0" max="1000" value={ppm} onChange={event => setPpm(Number(event.target.value))} /></label><button className="button primary" disabled={busy || !Number.isFinite(Number(mz)) || Number(mz) <= 0 || !Number.isFinite(ppm) || ppm < 0 || ppm > 1000}><Search />Show ion</button></form>
      {result && <div className="st-gene-result"><header><strong>{result.feature_name}</strong><span>{result.matched_mz?.length} matched features &middot; {result.unit}</span></header><svg viewBox="0 0 640 420" role="img" aria-label={`${result.feature_name} ion intensity`}><rect width="640" height="420" fill="var(--panel-strong)" />{spots.map(spot => <circle key={spot.barcode} cx={30 + (spot.x - minX) / spanX * 580} cy={390 - (spot.y - minY) / spanY * 370} r="2.5" fill={colors[Math.min(4, Math.floor(spot.value / high * 5))]}><title>{spot.barcode}: {spot.value} {result.unit}</title></circle>)}</svg><div className="st-legend"><span>0</span><i /><span>{high.toPrecision(4)}+</span></div></div>}
    </> : <>
      <div className="st-source"><label>Coordinate CSV<input value={path} onChange={event => {setPath(event.target.value); setInspection(null);}} placeholder="RC3.csv" disabled={!!jobId || busy} /></label><button className="icon-button" aria-label="Browse SCiLS coordinates" title="Browse SCiLS coordinates" disabled={!!jobId || busy} onClick={() => setPicker(true)}><FolderOpen /></button><button className="button secondary" disabled={busy || !!jobId || !path.trim()} onClick={() => void inspect()}>Inspect</button></div>
      {inspection && <div className="st-inspection"><strong>{inspection.n_spots.toLocaleString()} positioned spots &middot; {inspection.normalization}</strong><span>{inspection.coordinate_unit} &middot; spectrum spot ID offset +{inspection.spot_index_offset}</span>{inspection.warnings.map(warning => <span key={warning}>{warning}</span>)}</div>}
      <footer><button className="button quiet" onClick={() => jobId ? void api.cancelJob(projectKey, jobId) : onClose()}>{jobId ? "Cancel import" : "Cancel"}</button><button className="button primary" disabled={!inspection || busy || !!jobId || readOnly} onClick={async () => {setBusy(true); setError(""); try {const job = await api.importScils(projectKey, inspection!.source); setJobId(job.job_id); setStatus("queued");} catch (cause) {setError(String(cause));} finally {setBusy(false);}}}>Import</button></footer>
      {status && <p role="status">SCiLS import {status}</p>}
    </>}
    {error && <p className="panel-error" role="alert">{error}</p>}
  </section></div>;
}
