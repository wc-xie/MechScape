import { useState } from "react";
import { ReactFlow, Background, Controls, Handle, Position, applyNodeChanges, NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Download, FolderOpen, Plus, RotateCcw, Trash2 } from "lucide-react";
import { api, PauseFitModel, PauseFitOptions, PreprocessRecipe, RecipeNode } from "../../api/client";

const OUTPUTS: Record<string, string> = {source: "raw", calibrate: "calibrated", baseline: "calibrated", contact: "contact", elasticity: "result", joint_elasticity: "fitted_contact", exponential: "result", modulation: "result", adhesion: "result", results: "results"};
const INPUTS: Record<string, string[]> = {source: [], calibrate: ["raw"], baseline: ["calibrated"], contact: ["calibrated"], elasticity: ["contact"], joint_elasticity: ["calibrated"], exponential: ["calibrated", "contact"], modulation: ["contact", "fitted_contact"], adhesion: ["contact", "calibrated"], results: ["result", "fitted_contact"]};
const PAUSE_MODELS: Array<{id: PauseFitModel; label: string; equation: string}> = [
  {id: "single_exponential", label: "Single exponential", equation: "y = B + A exp(-t/tau)"},
  {id: "double_exponential", label: "Double exponential", equation: "y = B + A1 exp(-t/tau1) + A2 exp(-t/tau2)"},
  {id: "stretched_exponential", label: "Stretched exponential (KWW)", equation: "y = B + A exp(-(t/tau)^beta)"},
  {id: "power_law", label: "Regularized power law", equation: "y = B + A (1 + t/t_ref)^(-alpha)"},
];

function OperationNode({data}: NodeProps) {
  const item = data.item as RecipeNode;
  return <div className={`recipe-node ${item.operation}`}>
    {item.operation !== "source" && <Handle type="target" position={Position.Left} />}
    <strong>{item.label}</strong><small>{item.operation === "exponential" ? PAUSE_MODELS.find(model => model.id === (item.parameters.fit_model ?? "single_exponential"))?.label : item.operation}{item.segment !== "all" ? ` · ${item.segment} ${item.ordinal === null ? "all" : item.ordinal + 1}` : ""}</small>
    {item.operation !== "results" && <Handle type="source" position={Position.Right} />}
  </div>;
}
const NODE_TYPES = {operation: OperationNode};

export function RecipeEditor({recipe, onChange}: {recipe: PreprocessRecipe; onChange: (value: PreprocessRecipe) => void}) {
  const [selected, setSelected] = useState("calibrate");
  const [path, setPath] = useState("");
  const [operation, setOperation] = useState("elasticity");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [measured, setMeasured] = useState<Record<string, {width: number; height: number}>>({});
  const node = recipe.nodes.find(item => item.id === selected) ?? recipe.nodes[0];
  const pauseModel = node.parameters.fit_model ?? "single_exponential";
  const multiModel = pauseModel !== "single_exponential";
  const supportsQuality = ["1.2.0", "1.3.0"].includes(recipe.engine_version);
  const patch = (changes: Partial<RecipeNode>) => onChange({...recipe, nodes: recipe.nodes.map(item => item.id === node.id ? {...item, ...changes} : item)});
  const param = (key: string, value: any) => patch({parameters: {...node.parameters, [key]: value}});
  const pauseMode = (mode: string) => {
    const {pause_mode, allow_unknown_mode, ...parameters} = node.parameters;
    if (mode) Object.assign(parameters, {pause_mode: mode, channel: mode === "constant_force" ? "height" : "force"});
    onChange({...recipe, engine_version: mode && recipe.engine_version === "1.0.0" ? "1.1.0" : recipe.engine_version,
      nodes: recipe.nodes.map(item => item.id === node.id ? {...item, segment: "pause", parameters} : item)});
  };
  const setPauseModel = (model: PauseFitModel) => {
    const {fit_model, fit_options, ...parameters} = node.parameters;
    if (model !== "single_exponential") Object.assign(parameters, {fit_model: model, fit_options: {}, quality: parameters.quality ?? {max_relative_tau_se: 1, min_signal_snr: 3}});
    onChange({...recipe, engine_version: model !== "single_exponential" ? "1.3.0" : recipe.engine_version,
      nodes: recipe.nodes.map(item => item.id === node.id ? {...item, segment: "pause", parameters} : item)});
  };
  const load = async (value = path) => {
    setBusy(true); setError("");
    try { const result = await api.inspectRecipe(value); onChange(result.recipe); setSelected(result.recipe.nodes[1].id); }
    catch (cause) { setError(String(cause)); } finally { setBusy(false); }
  };
  const choose = async () => { const value = await window.mechscapeDesktop?.openPath("recipe"); if (value) {setPath(value); await load(value);} };
  const exportRecipe = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(recipe, null, 2)], {type: "application/json"}));
    const link = document.createElement("a"); link.href = url; link.download = `${recipe.name.replace(/[^a-z0-9_-]/gi, "_")}.mscape-recipe.json`; link.click(); URL.revokeObjectURL(url);
  };
  const preset = async (version: "1.1.0" | "1.2.0" | "1.3.0") => {
    setBusy(true); setError("");
    try {const value = await api.defaultRecipe(version); onChange(value); setSelected(value.nodes[1].id);}
    catch(cause) {setError(String(cause));} finally {setBusy(false);}
  };
  const add = () => {
    const template = recipe.nodes.find(item => item.operation === operation);
    const id = `node_${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;
    const segment = operation === "exponential" ? "pause" : operation === "modulation" ? "modulation" : operation === "adhesion" ? "retract" : "extend";
    const item: RecipeNode = template ? {...template, id, parameters: {...template.parameters}, position: {x: node.position.x + 240, y: node.position.y + 140}} : {
      id, operation, label: operation, segment, ordinal: null,
      parameters: ["elasticity", "joint_elasticity", "modulation"].includes(operation) ? {geometry: "sphere", tip_parameter: 1e-5, poisson_ratio: 0.5} : {}, position: {x: 850, y: 500},
    };
    const parent = INPUTS[operation]?.includes(OUTPUTS[node.operation]) ? node : recipe.nodes.find(n => INPUTS[operation]?.includes(OUTPUTS[n.operation]));
    const edges = [...recipe.edges];
    if (parent) edges.push({source: parent.id, target: id});
    if (["result", "fitted_contact"].includes(OUTPUTS[operation])) edges.push({source: id, target: recipe.nodes.find(n => n.operation === "results")!.id});
    onChange({...recipe, nodes: [...recipe.nodes, item], edges}); setSelected(id);
  };
  const number = (key: string, label: string, defaultValue: number, step = "any", allowEmpty = false) => <label className="recipe-field" key={key}><span>{label}</span><input type="number" step={step} value={node.parameters[key] ?? (allowEmpty ? "" : defaultValue)} onChange={event => param(key, event.target.value === "" && allowEmpty ? null : Number(event.target.value))} /></label>;
  const fitOption = (key: keyof PauseFitOptions, label: string, defaultValue?: number) => <label className="recipe-field" key={key}><span>{label}</span><input type="number" min="0" max={key.startsWith("beta_") ? 1 : undefined} step="any" placeholder="Automatic" value={node.parameters.fit_options?.[key] ?? defaultValue ?? ""} onChange={event => param("fit_options", {...node.parameters.fit_options, [key]: event.target.value === "" ? defaultValue ?? null : Number(event.target.value)})} /></label>;
  return <div className="recipe-editor">
    <div className="recipe-actions">
      <input aria-label="Recipe name" value={recipe.name} onChange={e => onChange({...recipe, name: e.target.value})} />
      <select aria-label="Native workflow preset" value={recipe.target === "native" && recipe.engine_version !== "1.0.0" ? recipe.engine_version : ""} disabled={busy} onChange={event => void preset(event.target.value as "1.1.0" | "1.2.0" | "1.3.0")}><option value="" disabled>Saved / imported recipe</option><option value="1.1.0">Fixed contact · 1.1</option><option value="1.2.0">Joint fit + QC · 1.2</option><option value="1.3.0">Multi-model pauses · 1.3</option></select>
      <button className="icon-button" title="Reset native preset" aria-label="Reset native preset" disabled={busy} onClick={() => void preset(recipe.engine_version === "1.3.0" ? "1.3.0" : recipe.engine_version === "1.2.0" ? "1.2.0" : "1.1.0")}><RotateCcw /></button>
      <button className="icon-button" title="Export recipe" aria-label="Export recipe" onClick={exportRecipe}><Download /></button>
    </div>
    <div className="recipe-load"><input aria-label="Recipe file path" placeholder="JPK or MechScape recipe path" value={path} onChange={e => setPath(e.target.value)} /><button className="button secondary" disabled={!path || busy} onClick={() => void load()}>Load</button>{window.mechscapeDesktop && <button className="icon-button" aria-label="Choose recipe file" title="Choose recipe" onClick={choose}><FolderOpen /></button>}</div>
    {error && <div role="alert" className="import-alert error">{error}</div>}
    {recipe.target === "jpk" && <div className="import-alert warning">JPK recipe · numerical equivalence pending validation</div>}
    {recipe.target === "native" && <div className="recipe-preview-stats">MechScape native methods · {recipe.engine_version} · not JPK-equivalent</div>}
    {recipe.engine_version === "1.0.0" && recipe.nodes.some(item => item.operation === "exponential") && <div className="import-alert warning">Legacy pause recipe · saved response channels are unchanged</div>}
    <div className="recipe-content">
      <div className="recipe-graph" aria-label="Preprocessing graph">
        <ReactFlow nodes={recipe.nodes.map(item => ({id: item.id, type: "operation", position: item.position, data: {item}, measured: measured[item.id], selected: item.id === node.id, deletable: !["source", "results"].includes(item.operation)}))}
          edges={recipe.edges.map(item => ({...item, id: `${item.source}-${item.target}`, animated: false}))} nodeTypes={NODE_TYPES} fitView minZoom={0.2} maxZoom={1.5}
          onNodeClick={(_, n) => setSelected(n.id)}
          onNodesChange={changes => {
            // Node dimensions are renderer state, not scientific recipe parameters.
            const dimensions = changes.filter(change => change.type === "dimensions");
            if (dimensions.length) setMeasured(previous => {
              const next = {...previous};
              let changed = false;
              for (const change of dimensions) if (change.dimensions && (next[change.id]?.width !== change.dimensions.width || next[change.id]?.height !== change.dimensions.height)) {
                next[change.id] = change.dimensions;
                changed = true;
              }
              return changed ? next : previous;
            });
            const edits = changes.filter(change => change.type === "position" || change.type === "remove");
            if (!edits.length) return;
            const updated = applyNodeChanges(edits, recipe.nodes.map(item => ({id: item.id, position: item.position, data: {item}})));
            const ids = new Set(updated.map(n => n.id));
            onChange({...recipe, nodes: updated.map(n => ({...(n.data.item as RecipeNode), position: n.position})), edges: recipe.edges.filter(e => ids.has(e.source) && ids.has(e.target))});
          }}
          onEdgesDelete={edges => onChange({...recipe, edges: recipe.edges.filter(e => !edges.some(d => d.source === e.source && d.target === e.target))})}
          isValidConnection={connection => !!INPUTS[recipe.nodes.find(n => n.id === connection.target)?.operation ?? ""]?.includes(OUTPUTS[recipe.nodes.find(n => n.id === connection.source)?.operation ?? ""]) && connection.source !== connection.target}
          onConnect={connection => {if (connection.source && connection.target && !recipe.edges.some(e => e.source === connection.source && e.target === connection.target)) onChange({...recipe, edges: [...recipe.edges, {source: connection.source, target: connection.target}]});}}>
          <Background /><Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <aside className="recipe-inspector">
        <label className="recipe-field"><span>Step</span><select aria-label="Selected processing step" value={node.id} onChange={e => setSelected(e.target.value)}>{recipe.nodes.map(n => <option key={n.id} value={n.id}>{n.label}</option>)}</select></label>
        <label className="recipe-field"><span>Label</span><input value={node.label} onChange={e => patch({label: e.target.value})} /></label>
        {node.operation === "exponential" && <>
          <label className="recipe-field"><span>Fit model</span><select aria-label="Pause fit model" value={pauseModel} disabled={recipe.target === "jpk"} onChange={event => setPauseModel(event.target.value as PauseFitModel)}>{PAUSE_MODELS.map(model => <option key={model.id} value={model.id}>{model.label}</option>)}</select></label>
          <output className="recipe-model-equation" aria-label="Pause model equation">{PAUSE_MODELS.find(model => model.id === pauseModel)?.equation}</output>
        </>}
        {!["source", "calibrate", "results"].includes(node.operation) && <>
          <label className="recipe-field"><span>Segment</span><select disabled={Boolean(node.parameters.pause_mode)} value={node.segment} onChange={e => patch({segment: e.target.value as RecipeNode["segment"]})}>{["extend", "pause", "modulation", "retract", "all"].map(s => <option key={s}>{s}</option>)}</select></label>
          <label className="recipe-field"><span>Occurrence</span><input type="number" min="1" placeholder="All matching segments" value={node.ordinal === null ? "" : node.ordinal + 1} onChange={e => patch({ordinal: e.target.value ? Number(e.target.value) - 1 : null, ...(!e.target.value && node.parameters.allow_unknown_mode ? {parameters: {...node.parameters, allow_unknown_mode: false}} : {})})} /></label>
        </>}
        {node.operation === "calibrate" && <>{number("spring_constant", "Spring constant (N/m)", 0, "any", true)}{number("deflection_sensitivity", "Deflection sensitivity (m/V)", 0, "any", true)}<small className="muted">Blank values use acquisition calibration.</small></>}
        {["baseline", "exponential", "modulation", "elasticity", "joint_elasticity", "adhesion"].includes(node.operation) && <>
          <label className="recipe-field"><span>Range</span><select value={node.parameters.range_type ?? "percentage"} onChange={e => param("range_type", e.target.value)}><option value="percentage">Fraction of samples</option><option value="absolute">Absolute axis range</option></select></label>
          {number("range_min", "Start", 0, "any", node.parameters.range_type === "absolute")}{number("range_max", "End", 1, "any", node.parameters.range_type === "absolute")}
        </>}
        {node.operation === "contact" && number("n_sigma", "Noise threshold (sigma)", 3)}
        {["elasticity", "joint_elasticity", "modulation"].includes(node.operation) && <>
          <label className="recipe-field"><span>Tip geometry</span><select value={node.parameters.geometry ?? "sphere"} onChange={e => param("geometry", e.target.value)}>{["sphere", "cone", "flat", ...(recipe.target === "jpk" ? ["triangular-pyramid", "quadratic-pyramid"] : [])].map(g => <option key={g}>{g}</option>)}</select></label>
          {number("tip_parameter", node.parameters.geometry === "cone" ? "Half-angle (rad)" : node.parameters.geometry?.includes("pyramid") ? "Face angle (degrees)" : "Radius (m)", 1e-5)}{number("poisson_ratio", "Poisson ratio", 0.5)}
        </>}
        {node.operation === "joint_elasticity" && <details><summary>Advanced fit limits</summary>{number("min_contact_samples", "Minimum contact samples", 20, "1")}{number("max_modulus_pa", "Maximum modulus (Pa)", 1e9)}{number("max_relative_modulus_se", "Maximum relative standard error", 1)}{number("min_signal_snr", "Minimum response / residual ratio", 3)}</details>}
        {node.operation === "exponential" && <>
          <label className="recipe-field"><span>Pause control mode</span><select aria-label="Pause control mode" value={node.parameters.pause_mode ?? ""} onChange={e => pauseMode(e.target.value)}><option value="">Manual response channel</option><option value="constant_force">Constant force (creep)</option><option value="constant_height">Constant height (relaxation)</option></select></label>
          <label className="recipe-field"><span>Response channel</span><select disabled={Boolean(node.parameters.pause_mode)} value={node.parameters.channel ?? "force"} onChange={e => param("channel", e.target.value)}><option value="force">Force (N)</option><option value="height">Measured height (m)</option></select></label>
          {node.parameters.pause_mode && <label className="recipe-field"><span><input type="checkbox" checked={Boolean(node.parameters.allow_unknown_mode)} disabled={node.ordinal === null} onChange={e => param("allow_unknown_mode", e.target.checked)} />Confirm mode when acquisition metadata is unknown</span></label>}
          <label className="recipe-field"><span><input type="checkbox" checked={node.parameters.accept_increase ?? true} onChange={event => param("accept_increase", event.target.checked)} />Allow negative {multiModel ? "response" : "exponential"} amplitude</span></label>
          {supportsQuality && <label className="recipe-field"><span><input type="checkbox" disabled={multiModel} checked={multiModel || Boolean(node.parameters.quality)} onChange={event => param("quality", event.target.checked ? {max_relative_tau_se: 1, min_signal_snr: 3} : null)} />{multiModel ? "Fit reliability checks" : "Profiled fit + reliability checks"}</span></label>}
          {multiModel && <details><summary>Advanced model limits</summary>{pauseModel !== "power_law" && <>{fitOption("tau_min_s", "Minimum time constant (s)")}{fitOption("tau_max_s", "Maximum time constant (s)")}</>}{pauseModel === "stretched_exponential" && <>{fitOption("beta_min", "Minimum beta", .05)}{fitOption("beta_max", "Maximum beta", 1)}</>}{pauseModel === "power_law" && <>{fitOption("power_time_reference_s", "Fixed time reference (s)")}{fitOption("alpha_min", "Minimum alpha", .05)}{fitOption("alpha_max", "Maximum alpha", 2)}</>}</details>}
          {node.parameters.quality && <details><summary>Advanced pause QC</summary>{["max_relative_tau_se", "min_signal_snr"].map((key, index) => <label className="recipe-field" key={key}><span>{index === 0 ? multiModel ? "Maximum relative parameter error" : "Maximum relative time-constant error" : "Minimum response / residual ratio"}</span><input type="number" min="0" step="any" value={node.parameters.quality[key]} onChange={event => param("quality", {...node.parameters.quality, [key]: Number(event.target.value)})} /></label>)}</details>}
        </>}
        {node.operation === "modulation" && <>{number("phase_offset_deg", "Phase offset (degrees)", 0)}{number("detrend_degree", "Trend degree", 1, "1")}</>}
        {Object.keys(node.parameters.jpk ?? {}).length > 0 && <details><summary>JPK settings</summary><pre>{JSON.stringify(node.parameters.jpk, null, 2)}</pre></details>}
        {!["source", "results"].includes(node.operation) && <button className="button quiet" onClick={() => onChange({...recipe, nodes: recipe.nodes.filter(n => n.id !== node.id), edges: recipe.edges.filter(e => e.source !== node.id && e.target !== node.id)})}><Trash2 />Remove step</button>}
      </aside>
    </div>
    <div className="recipe-add"><select aria-label="New processing operation" value={operation} onChange={e => setOperation(e.target.value)}>{["baseline", "contact", "elasticity", ...(supportsQuality ? ["joint_elasticity"] : []), "exponential", "modulation", "adhesion"].map(op => <option key={op} value={op}>{op === "joint_elasticity" ? "Joint elasticity + contact" : op === "exponential" ? "Pause response fit" : op}</option>)}</select><button className="button secondary" onClick={add}><Plus />Add step</button></div>
  </div>;
}
