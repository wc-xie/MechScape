import { useId, useState } from "react";
import { RecipePlot, RecipePlotAnnotation, RecipePreview as Preview } from "../../api/client";
import { ScanSearch } from "lucide-react";

function format(value: unknown): string {
  if (value === null || value === undefined) return "Missing";
  if (typeof value === "number") return value === 0 ? "0" : Math.abs(value) < 0.01 || Math.abs(value) > 1e4 ? value.toExponential(3) : value.toPrecision(4);
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function controlLabel(mode: string): string {
  return mode === "constant_force" ? "Constant force" : mode === "constant_height" ? "Constant height" : "Unknown";
}

function annotationValue(annotation: RecipePlotAnnotation, plot: RecipePlot): string {
  if (annotation.value !== undefined) return `${format(annotation.value)} ${annotation.unit ?? ""}`.trim();
  if (annotation.kind === "point") return `${format(annotation.x)} ${plot.x_unit}, ${format(annotation.y)} ${plot.y_unit}`;
  if (annotation.kind === "range") return `${format(annotation.x_start)} to ${format(annotation.x_end)} ${plot.x_unit}`;
  return annotation.y_start === annotation.y_end ? `${format(annotation.y_start)} ${plot.y_unit}` : `${format(annotation.y_start)} to ${format(annotation.y_end)} ${plot.y_unit}`;
}

export function CurvePlot({plot, residual = false, showAnnotations = true}: {plot: RecipePlot; residual?: boolean; showAnnotations?: boolean}) {
  const clipId = useId();
  const data = residual ? plot.residual ?? [] : plot.y;
  const points = plot.x.map((x, i) => [x, data[i]]).filter(p => p.every(v => typeof v === "number" && Number.isFinite(v))) as number[][];
  if (points.length < 2) return <div className="curve-plot-empty">No finite trace samples</div>;
  const annotations = (plot.annotations ?? []).filter(a => (a.kind === "point" ? [a.x, a.y] : a.kind === "line" ? [a.x_start, a.x_end, a.y_start, a.y_end] : [a.x_start, a.x_end]).every(v => typeof v === "number" && Number.isFinite(v))).filter(a => !residual || a.kind === "range");
  const xs = [...points.map(p => p[0]), ...annotations.flatMap(a => a.kind === "point" ? [a.x] : [a.x_start, a.x_end])];
  const ys = [...points.map(p => p[1]), ...(!residual ? plot.fitted?.filter((v): v is number => v !== null && Number.isFinite(v)) ?? [] : [0]), ...annotations.flatMap(a => a.kind === "point" ? [a.y] : a.kind === "line" ? [a.y_start, a.y_end] : [])];
  const [xmin, xmax, ylow, yhigh] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const padding = (yhigh - ylow || Math.abs(yhigh) || 1) * .06;
  const ymin = ylow - padding, ymax = yhigh + padding;
  const xscale = (x: number) => 72 + (x - xmin) / (xmax - xmin || 1) * 640;
  const yscale = (y: number) => 244 - (y - ymin) / (ymax - ymin || 1) * 218;
  const path = (values: Array<number | null>) => {
    let connected = false;
    return plot.x.map((x, i) => {
      const y = values[i];
      if (x === null || y === null || !Number.isFinite(x) || !Number.isFinite(y)) {connected = false; return "";}
      const command = connected ? "L" : "M";
      connected = true;
      return `${command}${xscale(x)},${yscale(y as number)}`;
    }).join(" ");
  };
  const visible = showAnnotations ? annotations : [];
  const badges: Array<[number, number]> = [];
  const positioned = visible.map((annotation, index) => {
    const x = annotation.kind === "point" ? xscale(annotation.x) : xscale((annotation.x_start + annotation.x_end) / 2);
    const y = annotation.kind === "range" ? 38 : annotation.kind === "point" ? yscale(annotation.y) : yscale((annotation.y_start + annotation.y_end) / 2);
    const bx = Math.max(84, Math.min(700, x + (annotation.kind === "point" ? 15 : 0)));
    const preferredY = Math.max(38, Math.min(232, y - (annotation.kind === "point" ? 15 : 0)));
    const candidates = [0, 24, -24, 48, -48, 72, -72, 96, -96, 120, -120, 144, -144, 168, -168, 192, -192].map(offset => Math.max(38, Math.min(232, preferredY + offset)));
    const by = candidates.find(candidate => badges.every(([px, py]) => Math.hypot(bx - px, candidate - py) >= 24)) ?? preferredY;
    badges.push([bx, by]);
    return {annotation, index, x, y, bx, by};
  });
  return <div className="recipe-plot-figure"><svg className="recipe-curve-plot" viewBox="0 0 760 292" role="img" aria-label={`${plot.name}${residual ? " residual" : ""} trace`}>
    <title>{plot.name}{residual ? " residuals" : ""}</title>
    <defs><clipPath id={clipId}><rect x="72" y="26" width="640" height="218" /></clipPath></defs>
    {visible.filter(a => a.kind === "range").map((a, i) => a.kind === "range" && <rect key={i} x={xscale(a.x_start)} y="26" width={Math.max(1, xscale(a.x_end) - xscale(a.x_start))} height="218" className="plot-annotation-range" />)}
    <line x1="72" y1="244" x2="712" y2="244" className="plot-axis" /><line x1="72" y1="26" x2="72" y2="244" className="plot-axis" />
    {[0, 0.25, 0.5, 0.75, 1].map(t => <g key={t}><line x1="72" x2="712" y1={26 + t * 218} y2={26 + t * 218} className="plot-grid" /><text x="64" y={30 + t * 218} textAnchor="end">{format(ymax - t * (ymax - ymin))}</text></g>)}
    <g clipPath={`url(#${clipId})`}><path d={path(data)} className="plot-trace" />{!residual && plot.fitted && <path d={path(plot.fitted)} className="plot-fit" />}
      {residual && <line x1="72" x2="712" y1={yscale(0)} y2={yscale(0)} className="plot-reference-line" />}
    </g>
    {positioned.map(({annotation: a, index, x, y, bx, by}) => <g key={index} className="plot-annotation" data-annotation-kind={a.kind} data-annotation-label={a.label}>
      <title>{a.label}: {annotationValue(a, plot)}</title>
      {a.kind === "point" && <><line x1={x} x2={x} y1={y} y2="244" className="plot-point-guide" /><circle cx={x} cy={y} r="5" className="plot-annotation-point" /><line x1={x} y1={y} x2={bx} y2={by} className="plot-point-guide" /></>}
      {a.kind === "line" && <><line x1={xscale(a.x_start)} y1={yscale(a.y_start)} x2={xscale(a.x_end)} y2={yscale(a.y_end)} className="plot-reference-line" />{a.x_start === a.x_end && <><line x1={x - 5} x2={x + 5} y1={yscale(a.y_start)} y2={yscale(a.y_start)} className="plot-reference-line" /><line x1={x - 5} x2={x + 5} y1={yscale(a.y_end)} y2={yscale(a.y_end)} className="plot-reference-line" /></>}</>}
      <circle cx={bx} cy={by} r="9" className="plot-annotation-badge" /><text x={bx} y={by + 3.5} textAnchor="middle" className="plot-annotation-number">{index + 1}</text>
    </g>)}
    <text x="72" y="262">{format(xmin)}</text><text x="712" y="262" textAnchor="end">{format(xmax)}</text><text x="390" y="284" textAnchor="middle">{plot.x_unit}</text><text x="10" y="15">{plot.y_unit}</text>
  </svg>{visible.length > 0 && <ol className="plot-annotation-legend" aria-label="Plot key points">{visible.map((annotation, i) => <li key={i}><span className="plot-legend-number" aria-hidden="true">{i + 1}</span><span><strong>{annotation.label}</strong><small>{annotationValue(annotation, plot)}</small></span></li>)}</ol>}</div>;
}

export function RecipePreviewPanel({preview, onInspect, busy = false}: {preview: Preview; onInspect?: (acquisition: string, index: number) => void; busy?: boolean}) {
  const [exampleIndex, setExampleIndex] = useState(0);
  const [nodeId, setNodeId] = useState("");
  const [plotIndex, setPlotIndex] = useState(0);
  const [residual, setResidual] = useState(false);
  const [showAnnotations, setShowAnnotations] = useState(true);
  const [acquisition, setAcquisition] = useState("");
  const [curveIndex, setCurveIndex] = useState(0);
  const example = preview.examples[Math.min(exampleIndex, preview.examples.length - 1)];
  if (!example) return <div className="import-alert warning">No preview examples</div>;
  const node = example.result.nodes.find(item => item.node_id === nodeId) ?? example.result.nodes[0];
  const plot = node?.plots[Math.min(plotIndex, node.plots.length - 1)];
  return <div className="recipe-preview">
    {onInspect && <div className="recipe-preview-toolbar"><label>Additional acquisition<select aria-label="Additional acquisition" value={acquisition} onChange={e => setAcquisition(e.target.value)}><option value="">Select acquisition</option>{preview.acquisitions.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Curve index<input aria-label="Preview curve index" type="number" min="0" step="1" value={curveIndex} onChange={e => setCurveIndex(Math.max(0, Number(e.target.value)))} /></label><button className="button secondary" disabled={busy || !acquisition || !Number.isInteger(curveIndex)} onClick={() => onInspect(acquisition, curveIndex)}><ScanSearch />Inspect curve</button></div>}
    <div className="recipe-preview-toolbar"><label>Acquisition<select aria-label="Preview acquisition" value={exampleIndex} onChange={e => {setExampleIndex(Number(e.target.value)); setPlotIndex(0); setResidual(false);}}>{preview.examples.map((item, i) => <option key={item.acquisition_id} value={i}>{item.source_name} · curve {item.result.curve_index}</option>)}</select></label><span className={`badge ${example.result.qc_status === "review_required" ? "warn" : example.result.status}`}>{example.result.qc_status === "review_required" ? "Review required" : example.result.status}</span></div>
    <div className="recipe-preview-stats"><span>{preview.n_acquisitions} acquisitions · {preview.n_curves.toLocaleString()} curves</span><span>Spring constant {format(example.calibration.spring_constant)} N/m</span><span>Sensitivity {format(example.calibration.deflection_sensitivity)} m/V</span></div>
    {preview.blockers.map(message => <div key={message} className="import-alert error" role="alert">{message}</div>)}
    <div className="recipe-preview-body"><nav className="recipe-stage-list" aria-label="Preview processing stages">{example.result.nodes.map(item => <button key={item.node_id} className={item.node_id === node?.node_id ? "active" : ""} onClick={() => {setNodeId(item.node_id); setPlotIndex(0); setResidual(false);}}><strong>{item.label}</strong><small>{item.warnings?.length ? "Review required" : item.status}</small></button>)}</nav>
      <section className="recipe-traces"><div className="recipe-trace-toolbar"><strong>{node?.label}</strong>{node?.plots.length > 1 && <select aria-label="Curve trace" value={Math.min(plotIndex, node.plots.length - 1)} onChange={e => {setPlotIndex(Number(e.target.value)); setResidual(false);}}>{node.plots.map((p, i) => <option key={`${p.name}-${i}`} value={i}>{p.name}</option>)}</select>}{plot?.annotations?.length ? <label><input type="checkbox" checked={showAnnotations} onChange={e => setShowAnnotations(e.target.checked)} />Key points</label> : null}{plot?.residual && <label><input type="checkbox" checked={residual} onChange={e => setResidual(e.target.checked)} />Residuals</label>}</div>
        {node?.error && <div className="import-alert warning">{node.error}</div>}{node?.warnings?.map(warning => <div key={warning} className="import-alert warning" role="status">{warning}</div>)}{plot ? <CurvePlot plot={plot} residual={residual} showAnnotations={showAnnotations} /> : <div className="curve-plot-empty">No trace for this stage</div>}
        <table className="recipe-metrics"><tbody>{Object.entries(node?.metrics ?? {}).map(([key, value]) => typeof value === "object" && value !== null ? Object.entries(value).map(([k, v]) => <tr key={`${key}-${k}`}><th>{key} · {k}</th><td>{format(v)}</td></tr>) : <tr key={key}><th>{key}</th><td>{format(value)}</td></tr>)}</tbody></table>
      </section>
    </div>
    <details className="recipe-protocol"><summary>Acquisition protocol · {example.segments.length} segments</summary><table><thead><tr><th>Segment</th><th>Control mode</th><th>Frequency</th><th>Samples</th><th>Selected</th></tr></thead><tbody>{example.segments.map(s => <tr key={s.id}><td>{s.style} {s.ordinal + 1}</td><td title={s.pause_option}>{s.style === "pause" ? controlLabel(s.control_mode) : ""}</td><td>{s.frequency_hz === null ? "" : `${s.frequency_hz} Hz`}</td><td>{s.samples}</td><td>{example.unselected_segments.includes(s.id) ? "No" : "Yes"}</td></tr>)}</tbody></table></details>
  </div>;
}
