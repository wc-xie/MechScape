import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Database, FileImage, FolderOpen, Import, Layers3, LoaderCircle, RefreshCw, Save, Search, X } from "lucide-react";
import { api, LibrarySample, SampleAcquisition, SampleBinding, SampleCatalog, SampleModality } from "../../api/client";
import { FileBrowser } from "../fs/FileBrowser";
import "./samples.css";

const LABELS: Record<SampleModality, string> = {
  mechanomics: "Mechanomics", histology: "Histology", multiplex_if: "Multiplex IF",
  spatial_transcriptomics: "Spatial transcriptomics", spatial_metabolomics: "Spatial metabolomics", single_cell: "Single-cell reference",
};

export function SampleLibrary({ binding, readOnly = false, onClose, onOpen, onImport, onAddModality, projectActionLabel = "Open project" }: {
  binding?: SampleBinding | null; readOnly?: boolean; onClose: () => void;
  projectActionLabel?: string;
  onOpen: (sample: LibrarySample, source: SampleAcquisition, projectPath: string) => Promise<void>;
  onImport?: (sample: LibrarySample, source: SampleAcquisition) => void;
  onAddModality?: (source: SampleAcquisition, path: string) => void;
}) {
  const [data, setData] = useState<SampleCatalog | null>(null);
  const [root, setRoot] = useState(binding?.dataset_root ?? "");
  const [query, setQuery] = useState("");
  const [study, setStudy] = useState("");
  const [modality, setModality] = useState("");
  const [selectedId, setSelectedId] = useState(binding?.sample.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [picker, setPicker] = useState(false);
  const [editing, setEditing] = useState(false);
  const [metadata, setMetadata] = useState<Record<string, string>>({});
  const dialog = useRef<HTMLElement>(null);
  const search = useRef<HTMLInputElement>(null);

  const load = async (folder = root) => {
    setBusy(true); setError("");
    try { const result = await api.samples(folder); setData(result); setRoot(result.root); }
    catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };
  useEffect(() => { void load(); }, []);
  useEffect(() => {search.current?.focus();}, [picker]);
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy && !picker) { event.preventDefault(); onClose(); }
      if (event.key !== "Tab" || picker) return;
      const controls = Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]') ?? []).filter(item => item.getClientRects().length);
      const first = controls[0]; const last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [busy, picker, onClose]);

  const allSamples = data?.samples ?? [];
  const selected = allSamples.find(item => item.id === selectedId);
  const studies = [...new Set(allSamples.map(item => item.study_name))].sort();
  const samples = useMemo(() => allSamples.filter(item => {
    const haystack = [item.name, item.tissue, item.group, item.study_name, item.specimen_id, item.condition].join(" ").toLowerCase();
    return (!query || haystack.includes(query.toLowerCase())) && (!study || item.study_name === study)
      && (!modality || item.acquisitions.some(source => source.modality === modality));
  }), [allSamples, query, study, modality]);

  const operate = async (action: () => Promise<void>) => {
    setBusy(true); setError("");
    try { await action(); } catch (cause) { setError(String(cause)); } finally { setBusy(false); }
  };
  const saveMetadata = () => operate(async () => {
    if (!selected) return;
    await api.updateSampleMetadata(selected.manifest_path, metadata);
    await load(); setEditing(false);
  });

  if (picker) return <FileBrowser mode="folder" onClose={() => setPicker(false)} onPick={path => { setPicker(false); void load(path); }} />;

  return <div className="modal-backdrop sample-backdrop">
    <section ref={dialog} className="sample-library" role="dialog" aria-modal="true" aria-labelledby="sample-library-title">
      <header className="sample-library-header"><h2 id="sample-library-title"><Layers3 /> Samples</h2><span>{allSamples.length} samples</span><button className="icon-button" aria-label="Close sample library" title="Close sample library" disabled={busy} onClick={onClose}><X /></button></header>
      <form className="sample-root" onSubmit={event => { event.preventDefault(); void load(); }}><label>Dataset folder<input value={root} onChange={event => setRoot(event.target.value)} placeholder="Dataset root" /></label><button type="button" className="icon-button" title="Choose dataset folder" aria-label="Choose dataset folder" onClick={async () => {
        if (!window.mechscapeDesktop) { setPicker(true); return; }
        const path = await window.mechscapeDesktop.openPath("folder", root || undefined); if (path) void load(path);
      }}><FolderOpen /></button><button className="icon-button" disabled={busy} title="Refresh sample catalog" aria-label="Refresh sample catalog">{busy ? <LoaderCircle className="spin" /> : <RefreshCw />}</button><button type="button" className="button secondary compact" disabled={busy || !root} onClick={() => void operate(async () => {setData(await api.createSampleCatalog(root));})}><Save /> Save catalog</button></form>
      <div className="sample-filters"><label className="sample-search"><Search /><input ref={search} aria-label="Search samples" placeholder="Search sample, tissue, group, specimen" value={query} onChange={event => {setQuery(event.target.value); setSelectedId(""); setEditing(false);}} /></label><label>Study<select aria-label="Study" value={study} onChange={event => {setStudy(event.target.value); setSelectedId(""); setEditing(false);}}><option value="">All studies</option>{studies.map(name => <option key={name}>{name}</option>)}</select></label><label>Modality<select aria-label="Modality" value={modality} onChange={event => {setModality(event.target.value); setSelectedId(""); setEditing(false);}}><option value="">All modalities</option>{Object.entries(LABELS).map(([id, label]) => <option value={id} key={id}>{label}</option>)}</select></label></div>
      {error && <p className="sample-message error" role="alert">{error}</p>}
      {data?.warnings.map(warning => <p className="sample-message" key={warning}>{warning}</p>)}
      <div className="sample-library-body">
        <div className="sample-table-wrap"><table className="sample-table"><thead><tr><th>Sample</th><th>Tissue / group</th><th>Modalities</th></tr></thead><tbody>{samples.map(sample => <tr key={sample.id} className={sample.id === selectedId ? "selected" : ""}><td><button onClick={() => {setSelectedId(sample.id); setEditing(false);}} aria-pressed={sample.id === selectedId}><strong>{sample.name}</strong><small>{sample.study_name}</small></button></td><td>{sample.tissue || "Not specified"}<small>{sample.group || sample.condition || "Unassigned"}</small></td><td><div className="sample-modality-list">{[...new Set(sample.acquisitions.map(source => source.modality))].map(kind => <span key={kind}>{LABELS[kind]}</span>)}</div></td></tr>)}</tbody></table>{!samples.length && <div className="sample-empty">{busy ? "Loading samples" : "No matching samples"}</div>}</div>
        <aside className="sample-details" aria-label="Sample details">{selected ? <>
          <header><div><h3>{selected.name}</h3><small>{selected.id}</small></div><button className="button quiet compact" disabled={!selected.manifest_path || busy} onClick={() => {setEditing(value => !value); setMetadata(Object.fromEntries(["name", "tissue", "group", "specimen_id", "section_id", "condition", "notes"].map(key => [key, String(selected[key as keyof LibrarySample] ?? "")])));}}>Edit metadata</button></header>
          {editing ? <form className="sample-metadata" onSubmit={event => {event.preventDefault(); void saveMetadata();}}>{["name", "tissue", "group", "specimen_id", "section_id", "condition", "notes"].map(key => <label key={key}>{key.replaceAll("_", " ")}<input aria-label={`Sample ${key.replaceAll("_", " ")}`} value={metadata[key] ?? ""} onChange={event => setMetadata({...metadata, [key]: event.target.value})} /></label>)}<div><button type="button" className="button quiet compact" onClick={() => setEditing(false)}>Cancel</button><button className="button primary compact" disabled={busy || !metadata.name?.trim()}><Save /> Save metadata</button></div></form> : <dl className="sample-facts"><div><dt>Study</dt><dd>{selected.study_name}</dd></div><div><dt>Specimen</dt><dd>{selected.specimen_id || "Not specified"}</dd></div><div><dt>Section</dt><dd>{selected.section_id || "Not specified"}</dd></div><div><dt>Condition</dt><dd>{selected.condition || "Not specified"}</dd></div></dl>}
          {selected.project_path && <section className="sample-source"><strong>Sample project</strong><p className="sample-source-path">{selected.project_path}</p><button className="button primary compact" disabled={busy} onClick={() => void operate(async () => {
            const source = selected.acquisitions.find(item => item.id === selected.project_acquisition_id);
            if (!source) throw new Error("The project's acquisition is missing from this sample");
            await onOpen(selected, source, selected.project_path!);
          })}><FolderOpen /> {projectActionLabel}</button></section>}
          <h4>Acquisitions and sources</h4>
          {selected.acquisitions.map(source => <SourceRow key={source.id} source={source} busy={busy} projectActionLabel={projectActionLabel} linkable={Boolean(selected.manifest_path)} onOpen={path => void operate(() => onOpen(selected, source, path))} onAdopt={!selected.project_path && !readOnly ? path => void operate(async () => {await api.adoptSampleProject({store_path: path, sample_manifest: selected.manifest_path, acquisition_id: source.id}); await load();}) : undefined} onImport={onImport && !selected.project_path ? () => onImport(selected, source) : undefined} onAdd={binding?.sample.id === selected.id && onAddModality && !readOnly ? path => onAddModality(source, path) : undefined} />)}
          {!!selected.reference_sources?.length && <><h4>Study references</h4>{selected.reference_sources.map(source => <section className="sample-source" key={source.id}><strong>{LABELS[source.modality]}</strong><p className="sample-source-path">{source.path}</p><p className="sample-source-status">Reference only · not a matched tissue section</p></section>)}</>}
        </> : <div className="sample-empty"><Layers3 /><span>Select a sample</span></div>}</aside>
      </div>
      <footer className="sample-library-footer"><span>{samples.length} of {allSamples.length} samples</span><span>Source files remain in their original folders</span></footer>
    </section>
  </div>;
}

function SourceRow({ source, busy, linkable, onOpen, onImport, onAdd, onAdopt, projectActionLabel }: { source: SampleAcquisition; busy: boolean; linkable: boolean; projectActionLabel: string; onOpen: (path: string) => void; onImport?: () => void; onAdopt?: (path: string) => void; onAdd?: (path: string) => void }) {
  const [project, setProject] = useState(source.project_paths?.[0] ?? "");
  const images = (source.image_paths ?? []).filter(path => /\.(svs|ome\.tiff?)$/i.test(path));
  const [image, setImage] = useState(images[0] ?? "");
  useEffect(() => {setProject(current => source.project_paths?.includes(current) ? current : source.project_paths?.[0] ?? "");}, [source.project_paths]);
  useEffect(() => {setImage(current => images.includes(current) ? current : images[0] ?? "");}, [source.image_paths]);
  return <section className="sample-source"><div className="sample-source-title">{source.modality === "mechanomics" ? <Database /> : <FileImage />}<div><strong>{source.name}</strong><small>{LABELS[source.modality]} · {source.available ? "Available" : "Offline"}</small></div></div><p className="sample-source-path" title={source.source_path}>{source.path}</p>
    {source.modality !== "mechanomics" && <p className="sample-source-status">{source.relationship === "unknown" ? "Section relationship unconfirmed" : source.relationship.replaceAll("_", " ")}{source.modality === "spatial_transcriptomics" && source.pixel_size_um === null ? " · Pixel scale uncalibrated" : ""}</p>}
    {source.modality === "mechanomics" ? <div className="sample-source-actions">{(source.project_paths?.length ?? 0) > 1 && <select aria-label={`Project for ${source.name}`} value={project} onChange={event => setProject(event.target.value)}>{source.project_paths!.map(path => <option key={path}>{path}</option>)}</select>}{project && <button className="button primary compact" disabled={busy || !source.available || !linkable} onClick={() => onOpen(project)}><ArrowRight /> {projectActionLabel}</button>}{project && onAdopt && <button className="button secondary compact" title="Create root project metadata without moving this store or raw files" disabled={busy || !source.available || !linkable} onClick={() => onAdopt(project)}><FolderOpen /> Use sample root</button>}{onImport && <button className="button secondary compact" disabled={busy || !source.available || !linkable} onClick={onImport}><Import /> Import acquisition</button>}</div>
      : source.modality === "spatial_transcriptomics" || source.modality === "spatial_metabolomics" ? <div className="sample-source-actions">{onAdd && <button className="button secondary compact" disabled={busy || !source.available} onClick={() => onAdd(source.source_path!)}><Import /> Import spots</button>}</div>
        : images.length ? <div className="sample-source-actions"><select aria-label={`Image for ${source.name}`} value={image} onChange={event => setImage(event.target.value)}>{images.map(path => <option key={path} value={path}>{path.split("/").pop()}</option>)}</select>{onAdd && <button className="button secondary compact" disabled={busy || !source.available} onClick={() => onAdd(image)}><Import /> Add image</button>}</div>
          : <p className="sample-source-status">No SVS or OME-TIFF image detected</p>}
  </section>;
}
