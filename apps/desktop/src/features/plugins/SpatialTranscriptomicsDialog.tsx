import { useEffect, useMemo, useState } from "react";
import { Database, FolderOpen, Search, X } from "lucide-react";
import { GeneValues, ModalityLayer, SpatialTranscriptomicsInspection, api } from "../../api/client";

const COLORS = ["#00204c", "#414d6b", "#7d8176", "#b7ab69", "#fee838"];

function spotColor(value: number, high: number) {
  const index = Math.min(COLORS.length - 1, Math.floor((Math.max(0, value) / Math.max(high, 1)) * COLORS.length));
  return COLORS[index];
}

export function SpatialTranscriptomicsDialog({ projectKey, layer, readOnly, onClose, onImported, initialPath }: {
  projectKey: string;
  initialPath?: string;
  layer?: ModalityLayer | null;
  readOnly: boolean;
  onClose: () => void;
  onImported: () => void;
}) {
  const [path, setPath] = useState(initialPath ?? "");
  const [inspection, setInspection] = useState<SpatialTranscriptomicsInspection | null>(null);
  const [gene, setGene] = useState("");
  const [result, setResult] = useState<GeneValues | null>(null);
  const [selected, setSelected] = useState<GeneValues["spots"][number] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [jobId, setJobId] = useState("");
  const [jobStatus, setJobStatus] = useState("");

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    const poll = async () => {
      try {
        const job = await api.job(projectKey, jobId);
        if (stopped) return;
        setJobStatus(job.status);
        if (job.status === "done") { onImported(); onClose(); }
        if (job.status === "failed" || job.status === "cancelled") { setError(job.error || `Import ${job.status}`); setJobId(""); }
      } catch (cause) { if (!stopped) setError(String(cause)); }
    };
    void poll();
    const timer = window.setInterval(poll, 1200);
    return () => { stopped = true; window.clearInterval(timer); };
  }, [jobId, projectKey, onClose, onImported]);

  const bounds = useMemo(() => {
    const spots = result?.spots ?? [];
    const xs = spots.map((item) => item.x); const ys = spots.map((item) => item.y);
    const values = spots.map((item) => item.value).sort((a, b) => a - b);
    return {
      minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys),
      high: values[Math.floor(values.length * 0.98)] ?? 1,
    };
  }, [result]);

  const inspect = async (source = path) => {
    if (!source.trim()) return;
    setBusy(true); setError("");
    try { setInspection(await api.inspectSpatialTranscriptomics(projectKey, source)); }
    catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };

  const search = async () => {
    if (!layer || !gene.trim()) return;
    setBusy(true); setError(""); setSelected(null);
    try { setResult(await api.geneValues(projectKey, layer.id, gene)); }
    catch (cause) { setResult(null); setError(String(cause)); }
    finally { setBusy(false); }
  };

  return <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="st-dialog" role="dialog" aria-modal="true" aria-labelledby="st-title">
      <header><div><span className="eyebrow">Spatial transcriptomics</span><h2 id="st-title"><Database /> {layer ? layer.name : "Import spots and counts"}</h2></div><button className="icon-button" title="Close" aria-label="Close" onClick={onClose}><X /></button></header>
      {layer ? <>
        <div className="st-summary"><span>{Number(layer.metadata.n_spots ?? 0).toLocaleString()} spots</span><span>{Number(layer.metadata.n_genes ?? 0).toLocaleString()} genes</span><span>{layer.calibrated ? "Calibrated" : "Source pixels; physical measurements unavailable"}</span></div>
        <form className="st-gene-search" onSubmit={(event) => { event.preventDefault(); void search(); }}><label>Gene symbol or ID<input value={gene} onChange={(event) => setGene(event.target.value)} placeholder="Actb" /></label><button className="button primary" disabled={busy || !gene.trim()}><Search /> Show expression</button></form>
        {result && <div className="st-gene-result"><header><strong>{result.gene_name}</strong><span>{result.spots.length} positioned spots · {result.unit}</span></header><svg viewBox="0 0 640 420" role="img" aria-label={`${result.gene_name} spatial expression`}>
          <rect width="640" height="420" fill="var(--panel-strong)" />
          {result.spots.map((spot) => {
            const x = 30 + (spot.x - bounds.minX) / (bounds.maxX - bounds.minX || 1) * 580;
            const y = 20 + (spot.y - bounds.minY) / (bounds.maxY - bounds.minY || 1) * 370;
            return <circle key={spot.barcode} cx={x} cy={y} r={selected?.barcode === spot.barcode ? 5 : 3} fill={spotColor(spot.value, bounds.high)} stroke={selected?.barcode === spot.barcode ? "#fff" : "none"} onClick={() => setSelected(spot)}><title>{spot.barcode}: {spot.value} counts</title></circle>;
          })}
          <text x="320" y="413" textAnchor="middle">Source X (px)</text><text x="12" y="210" transform="rotate(-90 12 210)" textAnchor="middle">Source Y (px)</text>
        </svg><div className="st-legend"><span>0</span><i /> <span>{Math.round(bounds.high)}+ counts</span></div>{selected && <p>{selected.barcode} · {selected.value} counts · ({selected.x}, {selected.y}) px</p>}</div>}
        {typeof layer.metadata.reference_image === "string" && layer.metadata.reference_image && <div className="st-reference"><span>Unregistered reference image</span><img src={api.spatialTranscriptomicsImageUrl(projectKey, layer.id)} alt={`${layer.name} tissue reference`} /></div>}
      </> : <>
        <div className="st-source"><label>Source folder<input value={path} onChange={(event) => { setPath(event.target.value); setInspection(null); }} placeholder="Folder containing filtered_feature_bc_matrix.h5" /></label><button className="button secondary" onClick={async () => { const selected = await window.mechscapeDesktop?.openPath("folder"); if (selected) { setPath(selected); void inspect(selected); } }} disabled={!window.mechscapeDesktop}><FolderOpen /> Browse</button><button className="button secondary" onClick={() => void inspect()} disabled={!path.trim() || busy}>Inspect</button></div>
        {inspection && <div className="st-inspection"><strong>{inspection.n_spots.toLocaleString()} spots · {inspection.n_genes.toLocaleString()} genes</strong><span>{inspection.positioned_spots.toLocaleString()} positioned · source pixels</span>{inspection.warnings.map((warning) => <span key={warning}>{warning}</span>)}</div>}
        <footer><button className="button quiet" onClick={onClose}>Cancel</button><button className="button primary" disabled={!inspection || busy || readOnly || !!jobId} onClick={async () => { setError(""); try { const job = await api.importSpatialTranscriptomics(projectKey, inspection!.source); setJobId(job.job_id); setJobStatus("queued"); } catch (cause) { setError(String(cause)); } }}>Import</button></footer>
        {jobStatus && <p className="st-job-status" role="status">Import {jobStatus}</p>}
      </>}
      {error && <p className="panel-error" role="alert">{error}</p>}
    </section>
  </div>;
}
