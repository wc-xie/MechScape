import { useEffect, useRef, useState } from "react";
import { Activity, ChevronDown, ChevronUp, Download, Table2 } from "lucide-react";
import { AnalysisRun, FeatureQuery, FeatureSummary, ProjectSummary, SelectionGroup, SitesCollection, api } from "../../api/client";
import { featureReference } from "../preprocessing/MechanicalFeatures";

type ResultTab = "summary" | "distribution" | "table" | "spatial" | "provenance";

export function ResultsDrawer({ summary, collectionId, frequencyHz, selection, channel, groups, analyses, onAnalyze, onSelect, onInspect }: {
  summary: ProjectSummary;
  sites: SitesCollection | null;
  selection: Set<string>;
  channel: string;
  groups: SelectionGroup[];
  analyses: AnalysisRun[];
  collectionId?: string;
  frequencyHz?: number;
  onAnalyze?: () => void;
  onSelect?: (ids: string[]) => void;
  onInspect?: (id: string) => void;
}) {
  const [tab, setTab] = useState<ResultTab>("summary");
  const [expanded, setExpanded] = useState(true);
  const [statistics, setStatistics] = useState<FeatureSummary | null>(null);
  const [records, setRecords] = useState<Record<string, string | number | null>[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [acceptedOnly, setAcceptedOnly] = useState(false);
  const currentQuery = useRef("");
  const selectedFeature = summary.parameter_set?.features.find(item => item.id === channel);
  const query: FeatureQuery = {
    feature_refs: selectedFeature ? [featureReference(summary.parameter_set!, channel)] : [],
    channels: selectedFeature ? [] : [channel], collection_id: collectionId,
    site_ids: selection.size ? [...selection].sort() : undefined,
    quality: acceptedOnly ? ["accepted"] : ["accepted", "review_required", "not_assessed"],
    frequency_hz: !selectedFeature && summary.channel_specs.some(item => item.quantity === channel && item.frequency_dependent) ? frequencyHz : undefined,
  };
  const queryJson = JSON.stringify(query);
  currentQuery.current = queryJson;
  useEffect(() => {
    let stopped = false;
    setStatistics(null); setRecords([]); setError(""); setLoading(false);
    if (!channel || !summary.channels.includes(channel)) return;
    setLoading(true);
    const timer = window.setTimeout(() => {
      Promise.all([api.featureSummary(summary.key, JSON.parse(queryJson)), api.featureRows(summary.key, { ...JSON.parse(queryJson), limit: 200 })])
        .then(([stats, page]) => { if (!stopped) { setStatistics(stats); setRecords(page.rows); } })
        .catch(cause => { if (!stopped) setError(String(cause)); })
        .finally(() => { if (!stopped) setLoading(false); });
    }, 180);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [queryJson, summary.key, summary.parameter_set?.content_hash, summary.channels]);
  const exportTable = async () => {
    try {
      const url = await api.exportFeatures(summary.key, { ...query, limit: 100_000 });
      const link = document.createElement("a"); link.href = url; link.download = `${summary.sample_id}-parameters.csv`; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (cause) { setError(String(cause)); }
  };
  const selectBin = async (left: number, right: number, last: boolean) => {
    if (!onSelect) return;
    const original = queryJson;
    const ids: string[] = [];
    try {
      let offset = 0;
      while (currentQuery.current === original) {
        const page = await api.featureRows(summary.key, { ...JSON.parse(original), offset, limit: 5000 });
        for (const row of page.rows) {
          const value = row[channel];
          if (typeof value === "number" && value >= left && (last ? value <= right : value < right)) ids.push(String(row.niche_id));
        }
        offset += page.limit;
        if (offset >= page.total) break;
      }
      if (currentQuery.current === original) onSelect(ids);
    } catch (cause) { setError(String(cause)); }
  };
  return (
    <section className={`results-drawer ${expanded ? "expanded" : "collapsed"}`}>
      <header className="results-header">
        <button className="drawer-toggle" onClick={() => setExpanded((value) => !value)} aria-label={expanded ? "Collapse results" : "Expand results"}>
          {expanded ? <ChevronDown /> : <ChevronUp />}
        </button>
        <strong>Results</strong>
        <span className="selection-badge">{selection.size ? `${selection.size.toLocaleString()} selected` : "Full collection"}</span>
        <label className="result-quality"><input type="checkbox" checked={acceptedOnly} onChange={event => setAcceptedOnly(event.target.checked)} />Accepted only</label>
        <nav className="result-tabs" aria-label="Results views">
          {(["summary", "distribution", "table", "spatial", "provenance"] as ResultTab[]).map((name) => (
            <button key={name} className={tab === name ? "active" : ""} onClick={() => { setTab(name); setExpanded(true); }}>
              {readable(name)}
            </button>
          ))}
        </nav>
        <button className="icon-button" title="Analyze this population" aria-label="Analyze this population" onClick={onAnalyze}><Activity /></button>
        <button className="icon-button" title="Export this population as CSV" aria-label="Export this population as CSV" onClick={() => void exportTable()} disabled={!statistics}><Download /></button>
      </header>
      {expanded && (
        <div className="results-body">
          {loading && <div className="loading-row">Reading full population</div>}
          {error && <div className="panel-error" role="alert">{error}</div>}
          {tab === "summary" && statistics && <ParameterSummary statistics={statistics} />}
          {tab === "distribution" && statistics && <ParameterHistogram feature={statistics.features[0]} onBin={selectBin} />}
          {tab === "table" && statistics && <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Niche</th><th>X (µm)</th><th>Y (µm)</th><th>{statistics.features[0]?.label} ({statistics.features[0]?.unit})</th><th>Quality</th></tr></thead><tbody>{records.map(row => <tr key={String(row.niche_id)}><td><button className="observation-link" onClick={() => onInspect?.(String(row.niche_id))}>{String(row.niche_id)}</button></td><td>{format(row.x_um)}</td><td>{format(row.y_um)}</td><td>{format(row[channel])}</td><td>{readable(String(row[`${channel}.quality`]))}</td></tr>)}</tbody></table><div className="table-limit">{records.length} of {statistics.total.toLocaleString()} observations</div></div>}
          {tab === "spatial" && <SpatialResult analyses={analyses} />}
          {tab === "provenance" && <Provenance summary={summary} analyses={analyses} groups={groups} />}
        </div>
      )}
    </section>
  );
}

function ParameterSummary({ statistics }: { statistics: FeatureSummary }) {
  const feature = statistics.features[0];
  if (!feature) return null;
  return <><div className="metric-strip"><Metric label="Population" value={statistics.total.toLocaleString()} detail={`${feature.n} eligible finite values`} /><Metric label={`Median ${feature.label}`} value={format(feature.median)} detail={feature.unit} /><Metric label="Mean" value={format(feature.mean)} detail={feature.unit} /><Metric label="Range" value={feature.min === null ? "Missing" : `${format(feature.min)} - ${format(feature.max)}`} detail={`${feature.missing} missing / filtered`} /></div><div className="quality-counts">{Object.entries(feature.quality).filter(([, count]) => count > 0).map(([state, count]) => <span key={state}>{readable(state)}: {count}</span>)}</div></>;
}

function ParameterHistogram({ feature, onBin }: { feature: FeatureSummary["features"][number] | undefined; onBin: (left: number, right: number, last: boolean) => void }) {
  if (!feature?.n) return <EmptyResult icon={<Table2 />} title="No eligible finite values" />;
  const { counts, edges } = feature.histogram;
  const peak = Math.max(...counts, 1);
  return <div className="histogram-wrap"><svg className="histogram" viewBox="0 0 720 130" role="group" aria-label={`${feature.label} distribution`}>
    <line x1="42" y1="108" x2="704" y2="108" />
    {counts.map((count, index) => <rect key={index} x={46 + index * 654 / counts.length} y={108 - 88 * count / peak}
      width={Math.max(1, 654 / counts.length - 2)} height={88 * count / peak} tabIndex={count ? 0 : -1} role="button" aria-disabled={!count}
      aria-label={`${count} niches, ${format(edges[index])} to ${format(edges[index + 1])} ${feature.unit}`}
      onClick={() => { if (count) onBin(edges[index], edges[index + 1], index === counts.length - 1); }}
      onKeyDown={event => { if (count && ["Enter", " "].includes(event.key)) { event.preventDefault(); onBin(edges[index], edges[index + 1], index === counts.length - 1); } }}>
      <title>{count} niches</title>
    </rect>)}
    <text x="42" y="126">{format(edges[0])}</text><text x="704" y="126" textAnchor="end">{format(edges.at(-1))}</text>
  </svg><div className="distribution-note"><strong>{feature.label} ({feature.unit})</strong><span>{feature.n.toLocaleString()} eligible finite observations</span></div></div>;
}

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="result-metric"><span>{label}</span><strong>{value}</strong><small>{detail}</small></div>;
}

function SpatialResult({ analyses }: { analyses: AnalysisRun[] }) {
  const spatial = [...analyses].reverse().find((item) => item.status === "done" && ["moran", "variogram", "cluster"].includes(item.kind));
  if (!spatial) return <EmptyResult icon={<Table2 />} title="Run a spatial analysis to populate this view" />;
  return <ResultRecord run={spatial} />;
}

function Provenance({ summary, analyses, groups }: { summary: ProjectSummary; analyses: AnalysisRun[]; groups: SelectionGroup[] }) {
  return (
    <div className="provenance-grid">
      <div><span>Source store</span><strong>{summary.path}</strong></div>
      <div><span>Processing records</span><strong>{Object.values(summary.stages).reduce((sum, stage) => sum + stage.runs, 0)}</strong></div>
      <div><span>Saved groups</span><strong>{groups.length}</strong></div>
      <div><span>Analysis versions</span><strong>{analyses.length}</strong></div>
      {summary.parameter_set && <><div><span>Parameter set / source run</span><strong>{summary.parameter_set.name} / {summary.parameter_set.run_id}</strong></div><div><span>Content hash</span><code>{summary.parameter_set.content_hash}</code></div></>}
    </div>
  );
}

function ResultRecord({ run }: { run: AnalysisRun }) {
  return (
    <div className="result-record">
      <div><span className={`status-mark ${run.status}`} /> <strong>{run.name}</strong></div>
      <span>{new Date(run.created_at).toLocaleString()}</span>
      <code>{JSON.stringify(run.result, null, 2).slice(0, 3600)}</code>
    </div>
  );
}

function EmptyResult({ icon, title }: { icon: React.ReactNode; title: string }) {
  return <div className="compact-empty">{icon}<span>{title}</span></div>;
}

function format(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Missing";
  return Math.abs(value) >= 1000 || (value !== 0 && Math.abs(value) < 0.01) ? value.toExponential(2) : value.toFixed(2);
}

function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
