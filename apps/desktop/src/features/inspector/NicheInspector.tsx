import { useEffect, useMemo, useState } from "react";
import { Activity, Check, ChevronRight, Microscope, RefreshCw, SlidersHorizontal, Waves } from "lucide-react";
import { CurveBundle, FeatureDetail, FeatureReference, FitRun, ProjectSummary, SiteDetail, api } from "../../api/client";
import { featureContext } from "../preprocessing/MechanicalFeatures";
import { QcViewer } from "../qc/QcViewer";
import { CurvePlot } from "../preprocessing/RecipePreview";

type InspectorTab = "details" | "curves" | "qc";

const DEFAULT_FIT = {
  spring_constant: 0,
  deflection_sensitivity: 0,
  tip_geometry: "sphere",
  tip_param: 0.00001,
  poisson_ratio: 0.5,
  baseline_method: "constant",
  baseline_fraction: 0.15,
  cp_method: "gof",
  cp_n_sigma: 3,
  creep_model: "sls_relax",
  phase_offset_deg: 0,
};

export function NicheInspector({ summary, siteId, featureId, qcReference, frequencyHz, refreshToken, onJob, onSelectSite }: {
  summary: ProjectSummary;
  siteId: string | null;
  featureId?: string;
  qcReference?: FeatureReference;
  frequencyHz?: number;
  refreshToken: number;
  onJob: (jobId: string) => void;
  onSelectSite: (siteId: string) => void;
}) {
  const [tab, setTab] = useState<InspectorTab>("details");
  const [detail, setDetail] = useState<SiteDetail | null>(null);
  const [curves, setCurves] = useState<CurveBundle | null>(null);
  const [curveIndex, setCurveIndex] = useState(0);
  const [fitOpen, setFitOpen] = useState(false);
  const [fitConfig, setFitConfig] = useState<Record<string, string | number>>(DEFAULT_FIT);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [savedFeature, setSavedFeature] = useState<FeatureDetail | null>(null);
  const parameterSet = summary.parameter_set;
  const inspectedFeatureId = qcReference?.feature_id ?? featureId;
  const inspectedSetId = qcReference?.feature_set_id ?? parameterSet?.id;
  const hasPublishedFeature = !!qcReference || !!parameterSet?.features.some(item => item.id === inspectedFeatureId);

  useEffect(() => {
    let stopped = false;
    setSavedFeature(null);
    if (siteId && inspectedFeatureId && inspectedSetId && hasPublishedFeature) {
      api.featureDetail(summary.key, siteId, inspectedFeatureId, inspectedSetId)
        .then(value => { if (!stopped) setSavedFeature(value); })
        .catch(cause => { if (!stopped) setError(String(cause)); });
    }
    return () => { stopped = true; };
  }, [siteId, inspectedFeatureId, summary.key, inspectedSetId, hasPublishedFeature]);

  useEffect(() => {
    let stopped = false;
    setDetail(null);
    setCurves(null);
    setError("");
    if (!siteId) return;
    api.site(summary.key, siteId, frequencyHz).then((result) => {
      if (stopped) return;
      setDetail(result);
      const sourceIndex = Number(result.metadata.curve_index);
      if (Number.isInteger(sourceIndex) && sourceIndex >= 0) setCurveIndex(sourceIndex);
    }).catch((cause) => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [frequencyHz, siteId, summary.key, refreshToken, parameterSet?.id]);

  useEffect(() => {
    if (!siteId || tab !== "curves") return;
    let stopped = false;
    setCurves(null);
    api.curves(summary.key, siteId, curveIndex, hasPublishedFeature).then(value => { if (!stopped) setCurves(value); }).catch((cause) => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [curveIndex, refreshToken, siteId, summary.key, tab, hasPublishedFeature]);

  useEffect(() => {
    if (!curves) return;
    setFitConfig((current) => ({
      ...current,
      spring_constant: curves.calibration.spring_constant_n_m || 0,
      deflection_sensitivity: curves.calibration.deflection_sensitivity_m_v || 0,
    }));
  }, [curves?.source_file]);

  if (!siteId) {
    return (
      <div className="inspector-empty">
        <Microscope />
        <strong>No niche selected</strong>
        <span>Select a niche to inspect measurements, raw traces, fit versions, and nearby observations.</span>
      </div>
    );
  }

  const runFit = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await api.createFit(summary.key, { site_id: siteId, curve_index: curveIndex, ...fitConfig });
      onJob(result.job_id);
      setFitOpen(false);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  };
  const calibrationReady = Number(fitConfig.spring_constant) > 0 && Number(fitConfig.deflection_sensitivity) > 0;

  return (
    <div className="niche-inspector">
      <div className="inspector-title">
        <div><span className="eyebrow">Niche</span><h2>{siteId}</h2></div>
        {detail && <span className={`coordinate-chip ${detail.original_coordinates ? "edited" : ""}`} title={detail.original_coordinates ? `Manually placed · acquired at ${format(detail.original_coordinates.x)}, ${format(detail.original_coordinates.y)} µm` : "Acquisition position"}>{format(detail.coordinates.x)}, {format(detail.coordinates.y)} µm{detail.original_coordinates ? " · moved" : ""}</span>}
      </div>
      <nav className="inspector-tabs">
        {(["details", "curves", "qc"] as InspectorTab[]).map((name) => (
          <button key={name} className={tab === name ? "active" : ""} onClick={() => setTab(name)}>{readable(name)}</button>
        ))}
      </nav>
      {error && <div className="panel-error" role="alert">{error}</div>}

      {tab === "details" && detail && (
        <div className="inspector-scroll">
          {savedFeature && <SavedParameter detail={savedFeature} onCurves={() => setTab("curves")} />}
          <InspectorSection title="Channel values">
            <dl className="value-list">
              {Object.entries(detail.values).map(([name, value]) => (
                <div key={name}><dt>{parameterSet?.features.find(item => item.id === name)?.label ?? readable(name)}</dt><dd>{format(value)} {summary.channel_meta[name]?.unit ?? ""}</dd></div>
              ))}
            </dl>
          </InspectorSection>
          <InspectorSection title="Acquisition & labels">
            <dl className="metadata-list">
              {Object.entries(detail.metadata).filter(([name]) => !["niche_id", "label"].includes(name)).map(([name, value]) => (
                <div key={name}><dt>{readable(name)}</dt><dd>{String(value ?? "Missing")}</dd></div>
              ))}
            </dl>
          </InspectorSection>
          <InspectorSection title="Nearest niches">
            <div className="neighbor-list">
              {detail.neighbors.map((neighbor) => (
                <button key={neighbor.niche_id} onClick={() => onSelectSite(neighbor.niche_id)}>
                  <span>{neighbor.niche_id}</span><small>{format(neighbor.distance_um)} µm</small><ChevronRight />
                </button>
              ))}
            </div>
          </InspectorSection>
        </div>
      )}

      {tab === "curves" && (
        <div className="inspector-scroll curve-inspector">
          <div className="curve-controls">
            <label>Curve
              {curves?.available_curve_indices?.length ? <select aria-label="Source curve" disabled={hasPublishedFeature} value={curveIndex} onChange={event => setCurveIndex(Number(event.target.value))}>{curves.available_curve_indices.map(index => <option key={index} value={index}>{index}</option>)}</select> : <input aria-label="Source curve" disabled={hasPublishedFeature} type="number" min="0" value={curveIndex} onChange={(event) => setCurveIndex(Number(event.target.value))} />}
            </label>
            <button className="button secondary compact" title={hasPublishedFeature ? "Published parameters are immutable. Create and publish a new workflow run in Process." : "Create a new legacy fit version"} disabled={hasPublishedFeature || summary.read_only || !curves?.series.length} onClick={() => setFitOpen((value) => !value)}>
              <SlidersHorizontal /> Re-fit
            </button>
          </div>
          {!curves && <div className="loading-row"><RefreshCw className="spin" /> Loading traces</div>}
          {curves?.message && <div className="notice compact-notice">{curves.message}</div>}
          {savedFeature && <><SavedParameter detail={savedFeature} />{savedFeature.plots.length ? savedFeature.plots.map((plot, index) => <div key={index}><CurvePlot plot={plot} />{plot.residual && <CurvePlot plot={plot} residual />}</div>) : <div className="notice compact-notice">This saved batch record contains parameters but no fitted trace. Raw acquisition traces are shown below; no fit has been recomputed.</div>}</>}
          {curves?.series.map((series) => <LineChart key={series.name} series={series} />)}
          {curves && Object.keys(curves.sweeps).length > 0 && <SweepChart curves={curves} />}
          {curves?.preprocessing?.run_id && <details open><summary>{curves.preprocessing.recipe_name} · active fit</summary>{curves.preprocessing.result.qc.map(message => <div className="notice compact-notice" key={message}>{message}</div>)}{curves.preprocessing.result.nodes.filter(node => node.node_id !== "source").map(node => <details key={node.node_id}><summary>{node.label} · {node.status}</summary>{node.plots.map((plot, index) => <div key={`${plot.name}-${index}`}><strong>{plot.name}</strong><CurvePlot plot={plot} />{plot.residual && <CurvePlot plot={plot} residual />}</div>)}</details>)}</details>}
          {fitOpen && (
            <div className="fit-form">
              <div className="fit-form-title"><Activity /><strong>Re-fit preview</strong></div>
              <div className="form-grid two-column">
                <label>Spring constant (N/m)<input type="number" min="0" step="any" value={fitConfig.spring_constant} onChange={(event) => setFitConfig({ ...fitConfig, spring_constant: Number(event.target.value) })} /></label>
                <label>Deflection sensitivity (m/V)<input type="number" min="0" step="any" value={fitConfig.deflection_sensitivity} onChange={(event) => setFitConfig({ ...fitConfig, deflection_sensitivity: Number(event.target.value) })} /></label>
                <label>Tip geometry<select value={fitConfig.tip_geometry} onChange={(event) => setFitConfig({ ...fitConfig, tip_geometry: event.target.value })}><option value="sphere">Sphere</option><option value="cone">Cone</option><option value="flat">Flat punch</option></select></label>
                <label>Tip parameter<input type="number" step="0.000001" value={fitConfig.tip_param} onChange={(event) => setFitConfig({ ...fitConfig, tip_param: Number(event.target.value) })} /></label>
                <label>Poisson ratio<input type="number" min="0" max="0.5" step="0.01" value={fitConfig.poisson_ratio} onChange={(event) => setFitConfig({ ...fitConfig, poisson_ratio: Number(event.target.value) })} /></label>
                <label>Contact point<select value={fitConfig.cp_method} onChange={(event) => setFitConfig({ ...fitConfig, cp_method: event.target.value })}><option value="gof">Goodness of fit</option><option value="threshold">Threshold</option><option value="rov">Ratio of variance</option></select></label>
                <label>Creep model<select value={fitConfig.creep_model} onChange={(event) => setFitConfig({ ...fitConfig, creep_model: event.target.value })}><option value="sls_relax">SLS relaxation</option><option value="kelvin_voigt">Kelvin-Voigt</option><option value="maxwell">Maxwell</option><option value="power_law">Power law</option></select></label>
                <label>Phase offset (°)<input type="number" min="-180" max="180" value={fitConfig.phase_offset_deg} onChange={(event) => setFitConfig({ ...fitConfig, phase_offset_deg: Number(event.target.value) })} /></label>
              </div>
              {!calibrationReady && <div className="notice compact-notice">Enter a positive measured cantilever calibration to enable re-fitting.</div>}
              <div className="fit-actions"><button className="button quiet compact" onClick={() => setFitOpen(false)}>Cancel</button><button className="button primary compact" disabled={busy || !calibrationReady} onClick={runFit}>{busy ? "Starting" : "Run as new version"}</button></div>
            </div>
          )}
          <FitVersions projectKey={summary.key} fits={curves?.fits ?? []} readOnly={summary.read_only} />
        </div>
      )}

      {tab === "qc" && <QcViewer projectKey={summary.key} stages={Object.keys(summary.stages)} />}
    </div>
  );
}

function SavedParameter({ detail, onCurves }: { detail: FeatureDetail; onCurves?: () => void }) {
  return <InspectorSection title={detail.feature.label}>
    <div className="saved-parameter-value"><strong>{format(detail.value)} {detail.feature.unit}</strong><span>{readable(detail.quality)}</span></div>
    <p className="parameter-context">{featureContext(detail.feature)}</p>
    <dl className="metadata-list"><div><dt>Parameter set</dt><dd>{detail.feature_set_name}</dd></div><div><dt>Run / node</dt><dd>{detail.origin.run_id} / {detail.origin.node_id}</dd></div><div><dt>Segment / metric</dt><dd>{detail.origin.metric_key}</dd></div><div><dt>Source curve</dt><dd>{detail.origin.acquisition_id} / {detail.origin.curve_index}</dd></div></dl>
    {detail.warnings.map(message => <div className="notice compact-notice" key={message}>{message}</div>)}
    <details><summary>Saved fit parameters</summary><dl className="metadata-list">{Object.entries(detail.metrics).filter(([, value]) => value === null || ["number", "string", "boolean"].includes(typeof value)).map(([name, value]) => <div key={name}><dt>{readable(name)}</dt><dd>{typeof value === "number" ? format(value) : String(value ?? "Missing")}</dd></div>)}</dl></details>
    {onCurves && <button className="button secondary compact" onClick={onCurves}><Waves />Inspect saved fit and raw curves</button>}
  </InspectorSection>;
}

function InspectorSection({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="inspector-section"><h3>{title}</h3>{children}</section>;
}

function LineChart({ series }: { series: CurveBundle["series"][number] }) {
  const path = useMemo(() => linePath(series.x, series.y, 304, 132), [series]);
  return (
    <figure className="curve-chart">
      <figcaption><strong>{series.name}</strong><span>{series.y_label} / {series.x_label}</span></figcaption>
      <svg viewBox="0 0 304 150" role="img" aria-label={`${series.name} curve`}>
        <line x1="34" y1="8" x2="34" y2="132" /><line x1="34" y1="132" x2="298" y2="132" />
        <path d={path} />
      </svg>
    </figure>
  );
}

function SweepChart({ curves }: { curves: CurveBundle }) {
  const entries = Object.entries(curves.sweeps);
  return (
    <figure className="curve-chart sweep-chart">
      <figcaption><strong>Frequency sweep</strong><span>{curves.frequency_hz.length} frequencies</span></figcaption>
      <svg viewBox="0 0 304 150" role="img" aria-label="Frequency sweep">
        <line x1="34" y1="8" x2="34" y2="132" /><line x1="34" y1="132" x2="298" y2="132" />
        {entries.map(([name, values], index) => (
          <path key={name} className={`series-${index}`} d={linePath(curves.frequency_hz, values.map((value) => value ?? Number.NaN), 304, 132)} />
        ))}
      </svg>
      <div className="chart-legend">{entries.map(([name], index) => <span key={name} className={`series-${index}`}>{readable(name)}</span>)}</div>
    </figure>
  );
}

function FitVersions({ projectKey, fits, readOnly }: { projectKey: string; fits: FitRun[]; readOnly: boolean }) {
  const [activating, setActivating] = useState("");
  if (!fits.length) return <div className="compact-empty"><Waves /><span>No fit versions for this niche</span></div>;
  return (
    <section className="fit-versions">
      <h3>Fit versions</h3>
      {[...fits].reverse().map((fit) => (
        <div className="fit-version" key={fit.id}>
          <div><span className={`status-mark ${fit.status}`} /><strong>{fit.active ? "Active fit" : `Fit ${fit.id.slice(0, 6)}`}</strong><small>{new Date(fit.created_at).toLocaleString()}</small></div>
          {fit.status === "done" && !fit.active && <button className="button quiet compact" disabled={readOnly || activating === fit.id} onClick={async () => { setActivating(fit.id); await api.activateFit(projectKey, fit.id); setActivating(""); }}><Check /> Activate</button>}
        </div>
      ))}
    </section>
  );
}

function linePath(x: number[], y: number[], width: number, height: number) {
  const pairs = x.map((value, index) => [value, y[index]] as const).filter((pair) => Number.isFinite(pair[0]) && Number.isFinite(pair[1]));
  if (pairs.length < 2) return "";
  const xs = pairs.map((pair) => pair[0]);
  const ys = pairs.map((pair) => pair[1]);
  const minX = Math.min(...xs); const maxX = Math.max(...xs);
  const minY = Math.min(...ys); const maxY = Math.max(...ys);
  return pairs.map(([xValue, yValue], index) => {
    const px = 34 + (xValue - minX) / (maxX - minX || 1) * (width - 40);
    const py = 8 + (1 - (yValue - minY) / (maxY - minY || 1)) * (height - 8);
    return `${index ? "L" : "M"}${px.toFixed(2)},${py.toFixed(2)}`;
  }).join(" ");
}

function format(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Missing";
  return Math.abs(value) >= 1000 || (value !== 0 && Math.abs(value) < 0.01) ? value.toExponential(2) : value.toFixed(2);
}

function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
