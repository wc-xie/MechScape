import { useEffect, useMemo, useState } from "react";
import { FileImage, FolderOpen, X } from "lucide-react";
import { api, JobStatus, MicroscopyInspection } from "../../api/client";

type StorageMode = "linked" | "managed";

export function MicroscopyImportDialog({
  projectKey,
  initialPath,
  onBrowse,
  onClose,
  onJob,
}: {
  projectKey: string;
  initialPath?: string;
  onBrowse: () => void;
  onClose: () => void;
  onJob: (jobId: string) => void;
}) {
  const [path, setPath] = useState(initialPath ?? "");
  const [inspection, setInspection] = useState<MicroscopyInspection | null>(null);
  const [series, setSeries] = useState(0);
  const [tIndex, setTIndex] = useState(0);
  const [zMode, setZMode] = useState<"max" | "plane">("max");
  const [zIndex, setZIndex] = useState(0);
  const [storageMode, setStorageMode] = useState<StorageMode>("linked");
  const [imageKind, setImageKind] = useState<"intensity" | "labels">("intensity");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => { if (initialPath) setPath(initialPath); }, [initialPath]);

  const selected = useMemo(() => inspection?.series.find((item) => item.index === series) ?? inspection?.series[0], [inspection, series]);
  const inspect = async () => {
    if (!path.trim()) return;
    setBusy(true); setMessage("");
    try {
      const result = await api.inspectMicroscopy(projectKey, path.trim());
      const job = await waitForJob(projectKey, result.job_id);
      if (job.status !== "done") throw new Error(job.error || "Microscopy inspection failed");
      const next = job.metrics.inspection as MicroscopyInspection | undefined;
      if (!next) throw new Error("Microscopy inspection returned no metadata");
      setInspection(next); setSeries(next.default_series); setName(next.name.replace(/\.(svs|ome\.tif|ome\.tiff)$/i, ""));
      setImageKind(next.image_kind); setTIndex(0); setZIndex(0);
    } catch (cause) { setMessage(String(cause)); }
    finally { setBusy(false); }
  };

  const submit = async () => {
    if (!inspection || !selected) return;
    setBusy(true); setMessage("");
    try {
      const result = await api.importMicroscopy(projectKey, {
        path: inspection.path,
        name: name.trim() || inspection.name,
        storage_mode: storageMode,
        series,
        t_index: tIndex,
        z_mode: zMode,
        z_index: zIndex,
        image_kind: imageKind,
        pixel_size_x_um: selected.pixel_size_x_um ?? inspection.pixel_size_x_um,
        pixel_size_y_um: selected.pixel_size_y_um ?? inspection.pixel_size_y_um,
      });
      onJob(result.job_id); onClose();
    } catch (cause) { setMessage(String(cause)); setBusy(false); }
  };

  return <div className="modal-backdrop" onClick={onClose}>
    <section className="microscopy-dialog" role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
      <header><div><span className="eyebrow">Explore</span><h2><FileImage /> Add microscopy image</h2></div><button className="icon-button" onClick={onClose} aria-label="Close"><X /></button></header>
      <div className="microscopy-source-row"><label>SVS or OME-TIFF source<input value={path} onChange={(event) => setPath(event.target.value)} placeholder="/path/to/slide.ome.tif" /></label><button className="button secondary" onClick={onBrowse}><FolderOpen /> Browse</button><button className="button secondary" disabled={!path.trim() || busy} onClick={inspect}>Inspect</button></div>
      {message && <p className="form-error">{message}</p>}
      {inspection && selected && <>
        <div className="microscopy-inspection-summary"><strong>{inspection.format === "svs" ? "SVS whole slide" : "OME-TIFF"}</strong><span>{(selected.width ?? inspection.width).toLocaleString()} × {(selected.height ?? inspection.height).toLocaleString()} px</span><span>{selected.axes} · {selected.dtype}</span><span>{selected.pixel_size_x_um ?? inspection.pixel_size_x_um ?? "?"} × {selected.pixel_size_y_um ?? inspection.pixel_size_y_um ?? "?"} µm/px</span></div>
        {inspection.warnings.map((warning) => <p className="form-warning" key={warning}>{warning}</p>)}
        <div className="microscopy-form-grid">
          <label>Name<input value={name} onChange={(event) => setName(event.target.value)} /></label>
          <label>Storage<select value={storageMode} onChange={(event) => setStorageMode(event.target.value as StorageMode)}><option value="linked">Linked (recommended)</option><option value="managed">Managed copy</option></select></label>
          {inspection.series.length > 1 && <label>Series<select value={series} onChange={(event) => setSeries(Number(event.target.value))}>{inspection.series.map((item) => <option key={item.index} value={item.index}>{item.index}: {item.name} ({item.width} × {item.height})</option>)}</select></label>}
          {selected.size_t && selected.size_t > 1 && <label>T index<input type="number" min="0" max={selected.size_t - 1} value={tIndex} onChange={(event) => setTIndex(Number(event.target.value))} /></label>}
          {selected.size_z && selected.size_z > 1 && <label>Z view<select value={zMode} onChange={(event) => setZMode(event.target.value as "max" | "plane")}><option value="max">Maximum-Z projection</option><option value="plane">Single Z plane</option></select></label>}
          {zMode === "plane" && selected.size_z && selected.size_z > 1 && <label>Z index<input type="number" min="0" max={selected.size_z - 1} value={zIndex} onChange={(event) => setZIndex(Number(event.target.value))} /></label>}
          <label>Image type<select value={imageKind} onChange={(event) => setImageKind(event.target.value as "intensity" | "labels")}><option value="intensity">Intensity / RGB</option><option value="labels">Categorical labels</option></select></label>
        </div>
        <div className="microscopy-channel-preview"><strong>Channels</strong>{selected.channels.map((item) => <span key={item.name}><i style={{ background: item.color ?? "#7d8b8b" }} />{item.name}</span>)}</div>
      </>}
      <footer><button className="button quiet" onClick={onClose}>Cancel</button><button className="button primary" disabled={!inspection || busy} onClick={submit}>{busy ? "Working…" : storageMode === "managed" ? "Import managed copy" : "Link image"}</button></footer>
    </section>
  </div>;
}

async function waitForJob(projectKey: string, jobId: string): Promise<JobStatus> {
  for (;;) {
    const job = await api.job(projectKey, jobId);
    if (["done", "failed", "cancelled", "skipped"].includes(job.status)) return job;
    await new Promise((resolve) => window.setTimeout(resolve, 500));
  }
}
