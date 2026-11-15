import { SdkAnalysisResult } from "./SdkAnalysisResult";
import { useEffect, useState } from "react";
import {
  Activity,
  Boxes,
  CheckCircle2,
  ChevronDown,
  CircleDot,
  GitCompareArrows,
  Network,
  Play,
  ScatterChart,
  TrendingUp,
} from "lucide-react";
import { AnalysisInputPreview, AnalysisKind, AnalysisRun, ProjectSummary, SelectionGroup, api } from "../../api/client";
import { SelectionMode } from "../canvas/Canvas";
import { featureContext, featureReference } from "../preprocessing/MechanicalFeatures";

const OPERATIONS: Array<{ kind: AnalysisKind; name: string; detail: string; icon: typeof Activity }> = [
  { kind: "group_compare", name: "Compare groups", detail: "Effect sizes with FDR correction", icon: GitCompareArrows },
  { kind: "correlation", name: "Channel correlation", detail: "Pairwise Spearman associations", icon: Network },
  { kind: "pca", name: "Principal components", detail: "Scaled deterministic PCA", icon: ScatterChart },
  { kind: "cluster", name: "Cluster niches", detail: "Seeded k-means assignments", icon: Boxes },
  { kind: "moran", name: "Spatial autocorrelation", detail: "Global Moran’s I and local scores", icon: CircleDot },
  { kind: "variogram", name: "Empirical variogram", detail: "Semivariance across spatial lags", icon: TrendingUp },
];

export function AnalysisWorkspace({ summary, initialChannel, initialCollectionId, groups, analyses, selection, onSelection, activeSite, onSelectedSite, onHoverSite, onJob }: {
  summary: ProjectSummary;
  initialChannel?: string;
  initialCollectionId?: string;
  groups: SelectionGroup[];
  analyses: AnalysisRun[];
  selection: Set<string>;
  onSelection: (ids: string[], mode: SelectionMode) => void;
  activeSite: string | null;
  onSelectedSite: (id: string | null) => void;
  onHoverSite: (id: string | null) => void;
  onJob: (jobId: string) => void;
}) {
  const [kind, setKind] = useState<AnalysisKind>("group_compare");
  const [channels, setChannels] = useState<string[]>(initialChannel ? [initialChannel] : (summary.parameter_set?.features.filter(item => item.role === "measurement").map(item => item.id) ?? summary.channels).slice(0, 4));
  const [groupIds, setGroupIds] = useState<string[]>(groups.slice(0, 2).map((group) => group.id));
  const [params, setParams] = useState({ clusters: 4, neighbors: 8, bins: 12, components: 3 });
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [activeResult, setActiveResult] = useState<string | null>(null);
  const [collectionId, setCollectionId] = useState(initialCollectionId || summary.scan_collections[0]?.id || "");
  const [combineCollections, setCombineCollections] = useState(false);
  const [frequencyHz, setFrequencyHz] = useState<number | undefined>(summary.scan_collections[0]?.frequencies_hz[0]);
  const [includeReview, setIncludeReview] = useState(false);
  const [includeUnassessed, setIncludeUnassessed] = useState(false);
  const [includeDiagnostics, setIncludeDiagnostics] = useState(false);
  const [selectionScope, setSelectionScope] = useState(selection.size > 0);
  const [missingPolicy, setMissingPolicy] = useState("complete_cases");
  const [inputPreview, setInputPreview] = useState<AnalysisInputPreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [previewBusy, setPreviewBusy] = useState(false);

  useEffect(() => {
    if (groupIds.length < 2 && groups.length >= 2) setGroupIds(groups.slice(0, 2).map((group) => group.id));
  }, [groupIds.length, groups]);

  const activeCollection = summary.scan_collections.find((item) => item.id === collectionId);
  const availableFeatures = summary.parameter_set?.features.filter(item =>
    (combineCollections || !collectionId || item.collection_ids.includes(collectionId)) &&
    (includeDiagnostics || item.role === "measurement"));
  const availableChannels = availableFeatures ? availableFeatures.map(item => item.id) : activeCollection
    ? [...new Set([...activeCollection.channels, ...activeCollection.dynamic_channels])]
    : summary.channels;
  useEffect(() => {
    setChannels((current) => {
      const retained = current.filter((name) => availableChannels.includes(name));
      return retained.length ? retained : availableChannels.slice(0, 4);
    });
    if (activeCollection?.frequencies_hz.length) {
      setFrequencyHz((current) => current !== undefined && activeCollection.frequencies_hz.includes(current) ? current : activeCollection.frequencies_hz[0]);
    } else {
      setFrequencyHz(undefined);
    }
  }, [collectionId, summary.parameter_set?.id, includeDiagnostics, combineCollections]);

  const operation = OPERATIONS.find((item) => item.kind === kind)!;
  const selectedRun = analyses.find((run) => run.id === activeResult) ?? [...analyses].reverse().find((run) => run.status === "done");
  const needsFrequency = channels.some((name) => summary.channel_specs.find((spec) => spec.quantity === name)?.frequency_dependent);
  const valid = channels.length >= (kind === "pca" ? 2 : 1) && (!needsFrequency || frequencyHz !== undefined) && (kind !== "group_compare" || groupIds.length === 2);

  const body = {
    kind, name: operation.name, channels,
    feature_refs: summary.parameter_set ? channels.map(id => featureReference(summary.parameter_set!, id)) : [],
    group_ids: kind === "group_compare" ? groupIds : [],
    site_ids: selectionScope ? [...selection].sort() : undefined,
    quality: ["accepted", ...(includeReview ? ["review_required"] : []), ...(includeUnassessed ? ["not_assessed"] : [])],
    missing_policy: missingPolicy === "median" && !["pca", "cluster"].includes(kind) ? "complete_cases"
      : missingPolicy === "pairwise" && !["correlation", "group_compare"].includes(kind) ? "complete_cases" : missingPolicy,
    params: { ...(kind === "cluster" ? { clusters: params.clusters } : kind === "moran" ? { neighbors: params.neighbors }
      : kind === "variogram" ? { bins: params.bins } : kind === "pca" ? { components: params.components } : {}),
      collection_ids: summary.n_scan_collections ? (combineCollections ? summary.scan_collections.map(item => item.id) : [collectionId]) : [],
      combine_collections: combineCollections, frequency_hz: needsFrequency ? frequencyHz : undefined }, seed: 0,
  };
  const bodyJson = JSON.stringify(body);
  useEffect(() => {
    let stopped = false;
    setInputPreview(null); setPreviewError("");
    if (!valid) { setPreviewBusy(false); return; }
    setPreviewBusy(true);
    const timer = window.setTimeout(() => {
      api.previewAnalysis(summary.key, JSON.parse(bodyJson)).then(value => { if (!stopped) setInputPreview(value); })
        .catch(cause => { if (!stopped) setPreviewError(String(cause)); })
        .finally(() => { if (!stopped) setPreviewBusy(false); });
    }, 250);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [bodyJson, valid, summary.key, groups, summary.parameter_set?.content_hash]);

  const run = async () => {
    setBusy(true);
    setError("");
    try {
      if (!inputPreview) return;
      const result = await api.createAnalysis(summary.key, { ...body, preview_hash: inputPreview.input_hash });
      onJob(result.job_id);
      setActiveResult(result.analysis_id);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="analysis-workspace">
      <section className="analysis-builder">
        <header className="workspace-section-header"><div><span className="eyebrow">Guided operation</span><h1>{operation.name}</h1><p>{operation.detail}</p></div></header>
        <div className="operation-grid">
          {OPERATIONS.map(({ kind: option, name, icon: Icon }) => (
            <button key={option} className={kind === option ? "active" : ""} onClick={() => setKind(option)}><Icon /><span>{name}</span></button>
          ))}
        </div>
        <div className="analysis-form">
          {summary.scan_collections.length > 0 && <fieldset><legend>Scan collection</legend><label className="analysis-collection-select">Active collection<select value={collectionId} disabled={combineCollections} onChange={(event) => setCollectionId(event.target.value)}>{summary.scan_collections.map((collection) => <option value={collection.id} key={collection.id}>{collection.label} · {collection.n_pixels.toLocaleString()} pixels</option>)}</select></label><label className="analysis-combine"><input type="checkbox" checked={combineCollections} onChange={(event) => setCombineCollections(event.target.checked)} /> Explicitly combine all resolutions</label>{combineCollections && <div className="notice compact-notice">This run will record every selected collection and sampling scale in provenance.</div>}{activeCollection?.frequencies_hz.length ? <label className="analysis-collection-select">Frequency<select value={frequencyHz ?? activeCollection.frequencies_hz[0]} onChange={(event) => setFrequencyHz(Number(event.target.value))}>{activeCollection.frequencies_hz.map((value) => <option key={value} value={value}>{value} Hz</option>)}</select></label> : null}</fieldset>}
          {kind === "group_compare" && (
            <fieldset><legend>Groups</legend><div className="choice-list">
              {groups.length ? groups.map((group) => (
                <label key={group.id}><input type="checkbox" checked={groupIds.includes(group.id)} onChange={(event) => setGroupIds(event.target.checked ? [...groupIds, group.id].slice(-2) : groupIds.filter((id) => id !== group.id))} /><span className="group-swatch" style={{ background: group.color }} />{group.name}<small>{group.niche_ids.length}</small></label>
              )) : <div className="form-empty">Create two selection groups in Explore first.</div>}
            </div></fieldset>
          )}
          <fieldset><legend>Channels</legend><div className="channel-check-grid">
            {availableChannels.map((channel) => { const feature = availableFeatures?.find(item => item.id === channel); return <label key={channel}><input type="checkbox" checked={channels.includes(channel)} onChange={(event) => setChannels(event.target.checked ? [...channels, channel] : channels.filter((name) => name !== channel))} /><span>{feature?.label ?? readable(channel)}{feature && <small>{feature.unit} · {featureContext(feature)}</small>}</span></label>; })}
          </div></fieldset>
          <fieldset><legend>Population & eligibility</legend><label className="analysis-collection-select">Population<select aria-label="Population" value={selectionScope ? "selection" : "collection"} onChange={event => setSelectionScope(event.target.value === "selection")}><option value="collection">Collection</option><option value="selection">Selection ({selection.size.toLocaleString()})</option></select></label>
            <label className="analysis-policy"><input type="checkbox" checked={includeReview} onChange={event => setIncludeReview(event.target.checked)} />Include review-required fits</label>
            <label className="analysis-policy"><input type="checkbox" checked={includeUnassessed} onChange={event => setIncludeUnassessed(event.target.checked)} />Include not-assessed fits</label>
            <label className="analysis-collection-select">Missing values<select aria-label="Missing values" value={body.missing_policy} onChange={event => setMissingPolicy(event.target.value)}><option value="complete_cases">Complete cases</option>{["group_compare", "correlation"].includes(kind) && <option value="pairwise">Per-feature / pairwise cases</option>}{["pca", "cluster"].includes(kind) && <option value="median">Median imputation (exploratory)</option>}</select></label>
          </fieldset>
          <button className="advanced-toggle" onClick={() => setAdvanced((value) => !value)}><ChevronDown className={advanced ? "open" : ""} /> Advanced parameters</button>
          {advanced && (
            <div className="advanced-fields">
              <label className="analysis-policy"><input type="checkbox" checked={includeDiagnostics} onChange={event => setIncludeDiagnostics(event.target.checked)} />Include diagnostics and calibration</label>
              {kind === "cluster" && <label>Clusters<input type="number" min="2" max="12" value={params.clusters} onChange={(event) => setParams({ ...params, clusters: Number(event.target.value) })} /></label>}
              {kind === "moran" && <label>Neighbors<input type="number" min="2" max="30" value={params.neighbors} onChange={(event) => setParams({ ...params, neighbors: Number(event.target.value) })} /></label>}
              {kind === "variogram" && <label>Lag bins<input type="number" min="4" max="30" value={params.bins} onChange={(event) => setParams({ ...params, bins: Number(event.target.value) })} /></label>}
              {kind === "pca" && <label>Components<input type="number" min="2" max="8" value={params.components} onChange={(event) => setParams({ ...params, components: Number(event.target.value) })} /></label>}
              <label>Random seed<input type="number" value="0" disabled /></label>
            </div>
          )}
          <div className="analysis-preview"><CheckCircle2 /><span><strong>Input preview</strong>{previewBusy ? "Checking eligibility" : inputPreview ? `${inputPreview.n_included.toLocaleString()} eligible niches · ${inputPreview.n_excluded} excluded · ${inputPreview.n_missing_removed} removed for missing values` : "Not ready"}</span></div>
          {inputPreview && <div className="input-coverage">{inputPreview.coverage.map(item => <div key={item.channel}><span>{item.label}</span><strong>{item.eligible} eligible</strong></div>)}<code title={inputPreview.input_hash}>Input {inputPreview.input_hash.slice(0, 12)}</code></div>}
          {previewError && <div className="panel-error" role="alert">{previewError}</div>}
          {kind === "pca" && channels.length < 2 && <div className="notice compact-notice">Select at least two channels for a two-dimensional PCA projection.</div>}
          {error && <div className="panel-error">{error}</div>}
          <button className="button primary run-analysis" disabled={!valid || !inputPreview || previewBusy || busy || summary.read_only} onClick={run}><Play />{busy ? "Starting" : "Run analysis"}</button>
        </div>
      </section>

      <section className="analysis-output">
        <header className="workspace-section-header inline"><div><span className="eyebrow">Saved results</span><h2>{selectedRun?.name ?? "No completed analysis"}</h2></div><span>{analyses.length} versions</span></header>
        {selectedRun?.input_snapshot?.input_hash && <div className="saved-input-context"><strong>{selectedRun.input_snapshot.n_included} pinned niches</strong><span>{selectedRun.input_snapshot.missing_policy}</span><code>{selectedRun.input_snapshot.input_hash.slice(0, 12)}</code>{selectedRun.input_snapshot.feature_refs.some(ref => ref.feature_set_hash !== summary.parameter_set?.content_hash) && <span>Historical parameter set</span>}</div>}
        {selectedRun ? <AnalysisResult projectKey={summary.key} run={selectedRun} selection={selection} onSelection={onSelection} activeSite={activeSite} onSelectedSite={onSelectedSite} onHoverSite={onHoverSite} /> : <div className="analysis-empty"><ScatterChart /><strong>No results yet</strong><span>Configure and run an operation to create an immutable result.</span></div>}
        <div className="run-list">
          {[...analyses].reverse().map((analysis) => (
            <button key={analysis.id} className={selectedRun?.id === analysis.id ? "active" : ""} onClick={() => setActiveResult(analysis.id)}>
              <span className={`status-mark ${analysis.status}`} /><span><strong>{analysis.name}</strong><small>{new Date(analysis.created_at).toLocaleString()}</small></span><em>{analysis.status}</em>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}

export function PcaProjection({ run, selection, onSelection, activeSite = null, onSelectedSite, onHoverSite, compact = false }: {
  run: AnalysisRun;
  selection: Set<string>;
  onSelection: (ids: string[], mode: SelectionMode) => void;
  activeSite?: string | null;
  onSelectedSite?: (id: string | null) => void;
  onHoverSite?: (id: string | null) => void;
  compact?: boolean;
}) {
  const scores = ((run.result.scores ?? []) as Array<{ niche_id: string; values: number[] }>).filter((item) => item.values.length >= 2);
  if (!scores.length) return <div className="analysis-empty"><ScatterChart /><span>PCA scores are unavailable.</span></div>;
  const xs = scores.map((item) => item.values[0]); const ys = scores.map((item) => item.values[1]);
  const minX = Math.min(...xs); const maxX = Math.max(...xs); const minY = Math.min(...ys); const maxY = Math.max(...ys);
  const width = compact ? 440 : 720; const height = compact ? 320 : 470;
  const project = (item: { values: number[] }) => [42 + (item.values[0] - minX) / (maxX - minX || 1) * (width - 64), 18 + (1 - (item.values[1] - minY) / (maxY - minY || 1)) * (height - 52)];
  return (
    <svg className="pca-plot" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="PCA projection">
      <line x1="42" y1={height - 30} x2={width - 16} y2={height - 30} /><line x1="42" y1="14" x2="42" y2={height - 30} />
      {scores.map((item) => {
        const [x, y] = project(item);
        const selected = selection.has(item.niche_id);
        const active = activeSite === item.niche_id;
        return <circle key={item.niche_id} cx={x} cy={y} r={selected || active ? 5 : 3} className={active ? "active" : selected ? "selected" : ""} onMouseEnter={() => onHoverSite?.(item.niche_id)} onMouseLeave={() => onHoverSite?.(null)} onClick={(event) => { onSelection([item.niche_id], event.altKey ? "subtract" : event.shiftKey ? "add" : "replace"); onSelectedSite?.(item.niche_id); }}><title>{item.niche_id}</title></circle>;
      })}
      <text x={width / 2} y={height - 6} textAnchor="middle">PC1</text><text x="12" y={height / 2} transform={`rotate(-90 12 ${height / 2})`} textAnchor="middle">PC2</text>
    </svg>
  );
}

function AnalysisResult({ projectKey, run, selection, onSelection, activeSite, onSelectedSite, onHoverSite }: { projectKey: string; run: AnalysisRun; selection: Set<string>; onSelection: (ids: string[], mode: SelectionMode) => void; activeSite: string | null; onSelectedSite: (id: string | null) => void; onHoverSite: (id: string | null) => void }) {
  if (run.status === "queued" || run.status === "running") return <div className="analysis-running"><Activity className="spin" /><strong>Analysis running</strong><span>The saved record will update when computation completes.</span></div>;
  if (run.status === "failed") return <div className="panel-error">{run.error ?? "Analysis failed"}</div>;
  if (run.result.tables && typeof run.result.tables === "object") return <SdkAnalysisResult projectKey={projectKey} run={run} />;
  if (run.kind === "pca") return <PcaProjection run={run} selection={selection} onSelection={onSelection} activeSite={activeSite} onSelectedSite={onSelectedSite} onHoverSite={onHoverSite} />;
  if (run.kind === "variogram") {
    const series = (run.result.rows ?? []) as Array<{ channel: string; lags: Array<{ lag_um: number; semivariance: number; pairs: number }> }>;
    const lagRows = series.flatMap((item) => item.lags.map((lag) => ({ channel: item.channel, ...lag })));
    return <div className="analysis-table-wrap"><table className="data-table"><thead><tr><th>Channel</th><th>Lag (µm)</th><th>Semivariance</th><th>Pairs</th></tr></thead><tbody>{lagRows.slice(0, 120).map((row, index) => <tr key={`${row.channel}-${index}`}><td>{readable(row.channel)}</td><td>{formatCell(row.lag_um)}</td><td>{formatCell(row.semivariance)}</td><td>{row.pairs}</td></tr>)}</tbody></table></div>;
  }
  const rows = (run.result.rows ?? []) as Array<Record<string, unknown>>;
  if (rows.length) {
    const columns = Object.keys(rows[0]).slice(0, 8);
    return <div className="analysis-table-wrap"><table className="data-table"><thead><tr>{columns.map((column) => <th key={column}>{readable(column)}</th>)}</tr></thead><tbody>{rows.slice(0, 100).map((row, index) => <tr key={index}>{columns.map((column) => <td key={column}>{formatCell(row[column])}</td>)}</tr>)}</tbody></table></div>;
  }
  const assignments = (run.result.assignments ?? []) as Array<{ niche_id: string; cluster: number }>;
  if (assignments.length) return <div className="cluster-summary"><strong>{new Set(assignments.map((item) => item.cluster)).size} clusters</strong><span>{assignments.length.toLocaleString()} assigned niches</span><button className="button secondary compact" onClick={() => onSelection(assignments.map((item) => item.niche_id), "replace")}>Select all assignments</button></div>;
  return <pre className="json-result">{JSON.stringify(run.result, null, 2)}</pre>;
}

function formatCell(value: unknown) {
  if (typeof value === "number") return Number.isFinite(value) ? (Math.abs(value) < 0.001 ? value.toExponential(2) : value.toFixed(3)) : "Missing";
  return String(value ?? "Missing");
}

function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
