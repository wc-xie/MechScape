import { useEffect, useState } from "react";
import { Boxes, FolderPlus, Library, Plus, Save, UsersRound, X } from "lucide-react";
import { CohortManifest, CohortSample, CohortSummary, ProjectSummary, api } from "../../api/client";
import { SampleLibrary } from "../samples/SampleLibrary";

export function CohortWorkspace({ summary, cohorts, onRefresh }: {
  summary: ProjectSummary;
  cohorts: CohortManifest[];
  onRefresh: () => void;
}) {
  const [activeId, setActiveId] = useState(cohorts[0]?.id ?? "");
  const [editing, setEditing] = useState(cohorts.length === 0);
  const [name, setName] = useState("New mechanomics cohort");
  const [description, setDescription] = useState("");
  const [samples, setSamples] = useState<CohortSample[]>([{
    project_path: summary.path,
    sample_id: summary.sample_binding?.sample.name ?? summary.sample_id,
    condition: summary.sample_binding?.sample.condition || summary.sample_binding?.sample.group || "Unassigned",
    batch: "",
    included: true,
  }]);
  const [cohortSummary, setCohortSummary] = useState<CohortSummary | null>(null);
  const [channel, setChannel] = useState("");
  const [error, setError] = useState("");
  const [sampleLibrary, setSampleLibrary] = useState(false);

  useEffect(() => {
    if (!activeId) return;
    api.cohortSummary(summary.key, activeId).then((result) => {
      setCohortSummary(result);
      setChannel((current) => current || result.shared_channels[0] || "");
    }).catch((cause) => setError(String(cause)));
  }, [activeId, summary.key]);

  const addSample = async () => {
    const path = await window.mechscapeDesktop?.openPath("folder");
    if (!path) return;
    setSamples([...samples, { project_path: path, sample_id: projectName(path), condition: "Unassigned", batch: "", included: true }]);
  };

  const save = async () => {
    setError("");
    try {
      const result = await api.createCohort(summary.key, { name, description, samples });
      setActiveId(result.id);
      setEditing(false);
      onRefresh();
    } catch (cause) {
      setError(String(cause));
    }
  };

  return (
    <div className="cohort-workspace">
      <aside className="cohort-list">
        <header><div><span className="eyebrow">Cohorts</span><h2>Sample sets</h2></div><button className="icon-button" title="New cohort" aria-label="New cohort" onClick={() => setEditing(true)}><Plus /></button></header>
        {cohorts.map((cohort) => <button key={cohort.id} className={activeId === cohort.id && !editing ? "active" : ""} onClick={() => { setActiveId(cohort.id); setEditing(false); }}><UsersRound /><span><strong>{cohort.name}</strong><small>{cohort.samples.length} samples</small></span></button>)}
      </aside>
      {editing ? (
        <section className="cohort-editor">
          <header className="workspace-section-header"><div><span className="eyebrow">Cohort manifest</span><h1>Create cohort</h1><p>Add compatible projects, then assign experimental condition and batch metadata.</p></div></header>
          <div className="cohort-fields"><label>Name<input value={name} onChange={(event) => setName(event.target.value)} /></label><label>Description<textarea rows={2} value={description} onChange={(event) => setDescription(event.target.value)} /></label></div>
          <div className="manifest-header"><strong>Samples</strong><div className="row"><button className="button secondary compact" onClick={() => setSampleLibrary(true)}><Library /> Browse samples</button><button className="button secondary compact" onClick={addSample}><FolderPlus /> Add project</button></div></div>
          <div className="manifest-table-wrap"><table className="data-table manifest-table"><thead><tr><th>Include</th><th>Sample</th><th>Condition</th><th>Batch</th><th>Project</th><th /></tr></thead><tbody>
            {samples.map((sample, index) => <tr key={`${sample.project_path}-${index}`}>
              <td><input type="checkbox" checked={sample.included} onChange={(event) => updateSample(samples, setSamples, index, "included", event.target.checked)} /></td>
              <td><input value={sample.sample_id} onChange={(event) => updateSample(samples, setSamples, index, "sample_id", event.target.value)} /></td>
              <td><input value={sample.condition} onChange={(event) => updateSample(samples, setSamples, index, "condition", event.target.value)} /></td>
              <td><input value={sample.batch} onChange={(event) => updateSample(samples, setSamples, index, "batch", event.target.value)} /></td>
              <td title={sample.project_path}>{sample.project_path}</td>
              <td><button className="icon-button" title="Remove sample" aria-label="Remove sample" disabled={samples.length === 1} onClick={() => setSamples(samples.filter((_, item) => item !== index))}><X /></button></td>
            </tr>)}
          </tbody></table></div>
          {error && <div className="panel-error">{error}</div>}
          <div className="cohort-actions"><button className="button quiet" onClick={() => setEditing(false)}>Cancel</button><button className="button primary" disabled={!name.trim() || summary.read_only} onClick={save}><Save /> Create cohort</button></div>
        </section>
      ) : cohortSummary ? (
        <section className="cohort-dashboard">
          <header className="workspace-section-header inline"><div><span className="eyebrow">Cohort workspace</span><h1>{cohortSummary.cohort.name}</h1><p>{cohortSummary.cohort.description || `${cohortSummary.samples.length} compatible samples`}</p></div><select value={channel} onChange={(event) => setChannel(event.target.value)}>{cohortSummary.shared_channels.map((name) => <option key={name} value={name}>{readable(name)}</option>)}</select></header>
          <div className="cohort-metrics"><div><span>Samples</span><strong>{cohortSummary.samples.length}</strong></div><div><span>Shared channels</span><strong>{cohortSummary.shared_channels.length}</strong></div><div><span>Total niches</span><strong>{cohortSummary.samples.reduce((sum, sample) => sum + sample.n_sites, 0).toLocaleString()}</strong></div><div><span>Batches</span><strong>{new Set(cohortSummary.samples.map((sample) => sample.batch).filter(Boolean)).size || 1}</strong></div></div>
          <div className="facet-grid">
            {cohortSummary.samples.map((sample) => <SampleFacet key={sample.project_key} sample={sample} channel={channel} all={cohortSummary.samples} />)}
          </div>
          <section className="batch-table"><header><div><span className="eyebrow">Batch assessment</span><h2>Sample medians</h2></div><span>Review condition and batch separation before group testing.</span></header><table className="data-table"><thead><tr><th>Sample</th><th>Condition</th><th>Batch</th><th>Median {readable(channel)}</th><th>Missing</th></tr></thead><tbody>{cohortSummary.samples.map((sample) => <tr key={sample.project_key}><td>{sample.sample_id}</td><td>{sample.condition}</td><td>{sample.batch || "Not set"}</td><td>{format(sample.medians[channel])}</td><td>{sample.missing_fraction[channel] == null ? "No eligible sites" : `${(sample.missing_fraction[channel]! * 100).toFixed(1)}%`}</td></tr>)}</tbody></table></section>
        </section>
      ) : (
        <div className="analysis-empty"><Boxes /><strong>Select a cohort</strong></div>
      )}
      {sampleLibrary && <SampleLibrary projectActionLabel="Add to cohort" onClose={() => setSampleLibrary(false)} onOpen={async (sample, source, path) => {
        if (samples.some(item => item.project_path === path || item.sample_uid === sample.id)) throw new Error("This sample is already included in the cohort");
        const opened = await api.openProject({store_path: path, sample_manifest: sample.manifest_path, acquisition_id: source.id});
        setSamples(current => [...current, {project_path: opened.path, sample_id: sample.name, condition: sample.condition || sample.group || "Unassigned", batch: "", included: true, sample_uid: sample.id, specimen_id: sample.specimen_id, section_id: sample.section_id, acquisition_id: source.id}]);
        setSampleLibrary(false);
      }} />}
    </div>
  );
}

function SampleFacet({ sample, channel, all }: { sample: CohortSummary["samples"][number]; channel: string; all: CohortSummary["samples"] }) {
  const values = all.map((item) => item.medians[channel]).filter((value): value is number => typeof value === "number");
  const min = values.length ? Math.min(...values) : 0; const max = values.length ? Math.max(...values) : 1;
  const value = sample.medians[channel];
  const position = typeof value === "number" ? (value - min) / (max - min || 1) : 0;
  return <article className="sample-facet"><header><strong>{sample.sample_id}</strong><span>{sample.condition}</span></header><div className="facet-plot"><span style={{ height: `${12 + position * 76}%` }} /><i>{format(value)}</i></div><footer><span>{sample.n_sites.toLocaleString()} niches</span><span>{sample.batch || "No batch"}</span></footer></article>;
}

function updateSample<K extends keyof CohortSample>(samples: CohortSample[], setSamples: (samples: CohortSample[]) => void, index: number, key: K, value: CohortSample[K]) {
  setSamples(samples.map((sample, item) => item === index ? { ...sample, [key]: value } : sample));
}

function projectName(path: string) {
  return (path.replace(/\\/g, "/").split("/").filter(Boolean).at(-1) ?? "Sample").replace(".mscape.zarr", "").replace(".mscape-project", "");
}

function format(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Missing";
  return Math.abs(value) >= 1000 || (value !== 0 && Math.abs(value) < 0.01) ? value.toExponential(2) : value.toFixed(2);
}

function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
