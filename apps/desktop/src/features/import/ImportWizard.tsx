import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Circle,
  Database,
  FolderOpen,
  HardDrive,
  Image as ImageIcon,
  Layers3,
  LoaderCircle,
  Microscope,
  LocateFixed,
  RotateCcw,
  ScanSearch,
  Settings2,
  TriangleAlert,
  X,
  XCircle,
} from "lucide-react";
import {
  ImportInspection,
  ImportSettings,
  JobStatus,
  ProjectSummary,
  ScanCatalog,
  SitesCollection,
  api,
  PreprocessRecipe,
  RecipePreview,
  SampleImportDiscovery,
} from "../../api/client";
import { Canvas, LandmarkPair, SelectionMode, SelectionTool } from "../canvas/Canvas";
import { RecipeEditor } from "../preprocessing/RecipeEditor";
import { RecipePreviewPanel } from "../preprocessing/RecipePreview";
import { FileBrowser } from "../fs/FileBrowser";
import { withRawSource } from "./sourceSettings";
import { OmicsSelection } from "./OmicsSelection";
import { OmicsRegistration } from "./OmicsRegistration";

type WizardStep = "source" | "omics" | "review" | "recipe" | "preview" | "process" | "register" | "finish";
type FinishMode = "explore" | "analyze";

const INITIAL_SETTINGS: ImportSettings = {
  processing_mode: "workflow",
  processed_dir: "",
  source_folder: "",
  sample_id: "",
  tiling_folder: "",
  base_dir: "",
  qi_folder: "",
  import_qi: true,
  selected_collection_ids: [],
  collection_overrides: {},
  output_resolution: "auto",
  overlap_handling: "last",
  use_gpu: true,
  apply_rotation: true,
  tile_rotation_deg: 270,
  aggregate: "median",
  raw_retention: "managed",
};

const STEPS: Array<{ id: WizardStep; label: string }> = [
  { id: "source", label: "Source" },
  { id: "omics", label: "Omics" },
  { id: "review", label: "Review" },
  { id: "recipe", label: "Recipe" },
  { id: "preview", label: "Preview" },
  { id: "process", label: "Process" },
  { id: "register", label: "Register" },
  { id: "finish", label: "Finish" },
];

export function ImportWizard({
  onClose,
  onFinish,
  initialSettings,
  onBrowseSamples,
}: {
  onClose: () => void;
  onFinish: (project: ProjectSummary, mode: FinishMode) => Promise<void>;
  initialSettings?: Partial<ImportSettings>;
  onBrowseSamples?: () => void;
}) {
  const [step, setStep] = useState<WizardStep>("source");
  const [settings, setSettings] = useState<ImportSettings>({...INITIAL_SETTINGS, ...initialSettings});
  const [inspection, setInspection] = useState<ImportInspection | null>(null);
  const [discovery, setDiscovery] = useState<SampleImportDiscovery | null>(null);
  const [tissueRegistration, setTissueRegistration] = useState(false);
  const [inspecting, setInspecting] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [error, setError] = useState("");
  const [folderPicker, setFolderPicker] = useState<"source_folder" | "tiling_folder" | "base_dir" | "qi_folder" | "processed_dir" | null>(null);
  const [jobId, setJobId] = useState("");
  const [job, setJob] = useState<JobStatus | null>(null);
  const [project, setProject] = useState<ProjectSummary | null>(null);
  const [recipe, setRecipe] = useState<PreprocessRecipe | null>(null);
  const [preview, setPreview] = useState<RecipePreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const finalizedJob = useRef("");
  const inspectionSequence = useRef(0);
  useEffect(() => {api.defaultRecipe().then(setRecipe).catch(cause => setError(String(cause)));}, []);

  const inspect = useCallback(async (changes: Partial<ImportSettings> = {}, moveForward = false) => {
    const next = { ...settings, ...changes };
    if (!next.source_folder.trim()) {
      setError("Choose the folder that contains this experiment's raw data.");
      return;
    }
    setSettings(next);
    const sequence = ++inspectionSequence.current;
    setInspecting(true);
    setError("");
    try {
      const result = await api.inspectImport(next);
      if (sequence !== inspectionSequence.current) return;
      setInspection(result);
      setSettings((current) => ({
        ...current,
        source_folder: result.source_folder,
        sample_manifest: result.sample_binding?.manifest_path ?? "",
        acquisition_id: result.sample_binding?.acquisition_id ?? "",
        sample_id: result.sample_id,
        tiling_folder: result.tiling_folder,
        base_dir: result.base_dir,
        qi_folder: result.qi_folder,
        import_qi: result.import_qi,
        processed_dir: next.processing_mode === "jpk_tsv" && next.processed_dir ? result.processed_dir : "",
        selected_collection_ids: current.selected_collection_ids.length
          ? current.selected_collection_ids.filter((id) => result.scan_collections.some((item) => item.id === id))
          : result.scan_collections.map((item) => item.id),
      }));
      if (moveForward) setStep("review");
    } catch (cause) {
      if (sequence === inspectionSequence.current) setError(cleanError(cause));
    } finally {
      if (sequence === inspectionSequence.current) setInspecting(false);
    }
  }, [settings]);

  const discoverSample = async (next = settings) => {
    if (!next.source_folder.trim()) return;
    const sequence = ++inspectionSequence.current;
    setInspecting(true); setError(''); setInspection(null);
    try {
      const result = await api.discoverImport(next);
      if (sequence !== inspectionSequence.current) return;
      setDiscovery(result);
      setSettings({...next, source_folder: result.primary_source, base_dir: result.primary_source,
        sample_folder: result.sample_folder, sample_id: next.sample_id || result.sample_name,
        selected_modality_ids: result.modalities.filter(item => item.supported).map(item => item.id)});
      setStep('omics');
    } catch (cause) { if (sequence === inspectionSequence.current) setError(cleanError(cause)); }
    finally { if (sequence === inspectionSequence.current) setInspecting(false); }
  };
  useEffect(() => {if (initialSettings?.source_folder) void discoverSample();}, []);

  const chooseFolder = useCallback(async (field: "source_folder" | "tiling_folder" | "base_dir" | "qi_folder" | "processed_dir") => {
    const desktop = window.mechscapeDesktop;
    if (!desktop) { setFolderPicker(field); return; }
    const selected = await desktop.openPath("folder", settings[field] || settings.source_folder || undefined);
    if (!selected) return;
    if (field === "source_folder") {
      setPreview(null);
      await discoverSample({...withRawSource(settings, selected), import_qi: true});
    } else {
      await inspect({ [field]: selected, ...(field === "qi_folder" ? { import_qi: true } : {}), ...(field === "processed_dir" ? {selected_collection_ids: []} : {}) });
    }
  }, [inspect, settings]);

  const startExisting = async () => {
    if (!discovery?.existing_project) return;
    setError(''); setInspecting(true);
    try {
      const opened = await api.openProject({store_path: discovery.existing_project});
      setProject(opened);
      if (!(settings.selected_modality_ids?.length)) {setJobId(''); setStep('register'); return;}
      const result = await api.importSampleModalities(opened.key, settings);
      finalizedJob.current = ''; setJob(null); setStep('process'); setJobId(result.job_id);
    } catch (cause) {setError(cleanError(cause));}
    finally {setInspecting(false);}
  };

  const startImport = async (processCurves = settings.processing_mode !== 'jpk_tsv' && Boolean(settings.preprocessing_recipe)) => {
    if (discovery?.existing_project) { await startExisting(); return; }
    if (!inspection?.can_start) return;
    setError("");
    setStep("process");
    setJob(null);
    try {
      const result = await api.startImport({...settings, preprocessing_recipe: processCurves ? recipe : null, preview_recipe_hash: processCurves ? preview?.recipe_hash : ""});
      setJobId(result.job_id);
    } catch (cause) {
      setError(cleanError(cause));
    }
  };
  const previewCurves = async (acquisition_id?: string, curve_index?: number) => {
    if (!recipe) return;
    setPreviewing(true); setError("");
    try {
      const result = await api.previewRecipe({source_folder: settings.base_dir || settings.source_folder, recipe, selected_collection_ids: settings.selected_collection_ids, acquisition_id, curve_index});
      setPreview(result); setSettings(current => ({...current, preprocessing_recipe: recipe, preview_recipe_hash: result.recipe_hash})); setStep("preview");
    } catch (cause) { setError(cleanError(cause)); } finally {setPreviewing(false);}
  };

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    const poll = async () => {
      try {
        const next = await api.importStatus(jobId);
        if (stopped) return;
        setJob(next);
        if (next.status === "done" && finalizedJob.current !== jobId) {
          finalizedJob.current = jobId;
          const destination = String(next.metrics.destination ?? "");
          const opened = await api.openProject({ store_path: destination });
          if (stopped) return;
          setProject(opened);
          setStep("register");
        }
      } catch (cause) {
        if (!stopped) setError(cleanError(cause));
      }
    };
    void poll();
    const timer = window.setInterval(poll, 1200);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [jobId]);

  const active = job?.status === "queued" || job?.status === "running";
  const visibleSteps = STEPS.filter(item => !(settings.processing_mode === 'jpk_tsv' && item.id === 'preview') && !(discovery?.existing_project && ['review', 'recipe', 'preview'].includes(item.id)));
  const stepIndex = visibleSteps.findIndex((item) => item.id === step);

  return (
    <div className="import-wizard">
      {folderPicker && <FileBrowser mode="folder" onClose={() => setFolderPicker(null)} onPick={path => {
        const field = folderPicker; setFolderPicker(null);
        if (field === "source_folder") void discoverSample(withRawSource(settings, path));
        else void inspect({[field]: path, ...(field === "processed_dir" ? {selected_collection_ids: []} : {})});
      }} />}
      <header className="import-wizard-bar">
        <div className="home-brand"><span className="brand-mark">M</span><strong>MechScape</strong></div>
        <div className="import-title"><span>Import experiment</span><small>{settings.sample_id || "New project"}</small></div>
        <button className="icon-button" onClick={onClose} disabled={active} aria-label="Close import wizard" title={active ? "Cancel the import before closing" : "Close"}><X /></button>
      </header>

      <div className="import-wizard-body">
        <aside className="import-stepper" aria-label="Import progress">
          <span className="eyebrow">Import workflow</span>
          <ol>{visibleSteps.map((item, index) => {
            const completed = index < stepIndex;
            const current = item.id === step;
            return <li key={item.id} className={`${completed ? "complete" : ""} ${current ? "current" : ""}`} aria-current={current ? "step" : undefined}>
              <span>{completed ? <Check /> : index + 1}</span><strong>{settings.processing_mode === 'jpk_tsv' && item.id === 'recipe' ? 'JPK TSVs' : settings.processing_mode === 'jpk_tsv' && item.id === 'process' ? 'Import' : item.label}</strong>
            </li>;
          })}</ol>
          <div className="import-policy"><HardDrive /><span><strong>Saved beside raw data</strong><small>Existing compatible projects resume safely.</small></span></div>
        </aside>

        <main className={`import-stage import-stage-${step}`}>
          {step === "source" && onBrowseSamples && <button className="button secondary" onClick={onBrowseSamples}><Layers3 /> Browse samples</button>}
          {step === "source" && <SourceStep
            settings={settings}
            inspecting={inspecting}
            error={error}
            onSettings={next => {inspectionSequence.current++; setInspecting(false); setSettings(withRawSource(settings, next.source_folder)); setInspection(null); setDiscovery(null); setPreview(null); setError("");}}
            onChoose={() => chooseFolder("source_folder")}
            onInspect={() => void discoverSample()}
            onClose={onClose}
          />}
          {step === 'omics' && discovery && <OmicsSelection discovery={discovery} settings={settings} busy={inspecting} error={error} onSettings={setSettings} onBack={() => setStep('source')} onContinue={() => discovery.existing_project ? void startExisting() : void inspect({}, true)} />}
          {step === "review" && inspection && <ReviewStep
            inspection={inspection}
            settings={settings}
            advanced={advanced}
            inspecting={inspecting}
            error={error}
            onAdvanced={() => setAdvanced((value) => !value)}
            onSettings={setSettings}
            onInspect={inspect}
            onChoose={chooseFolder}
            onBack={() => setStep(discovery ? "omics" : "source")}
            onStart={() => {setError(""); setStep("recipe");}}
          />}
          {step === "recipe" && <div className="import-recipe-stage">
            <div className="import-heading"><span className="eyebrow">Force-curve preprocessing</span><h1>{settings.processing_mode === 'jpk_tsv' ? 'Import processed measurements' : 'Build the analysis workflow'}</h1></div>
            <div className="processing-source" role="radiogroup" aria-label="Mechanical parameter source">
              {([['workflow', 'Process raw curves'], ['jpk_tsv', 'JPK processed TSVs']] as const).map(([value, label]) => <label key={value}><input type="radio" name="processing-source" value={value} checked={(settings.processing_mode ?? 'workflow') === value} onChange={() => {
                setPreview(null);
                void inspect({processing_mode: value, processed_dir: value === 'jpk_tsv' ? settings.processed_dir || inspection?.processed_dir || '' : '', selected_collection_ids: []});
              }} />{label}</label>)}
            </div>
            {settings.processing_mode === 'jpk_tsv' ? <section className="import-section">
              <PathField label="JPK processed TSV folder" value={settings.processed_dir ?? ''} onValue={value => {inspectionSequence.current++; setInspecting(false); setSettings({...settings, processed_dir: value, selected_collection_ids: []}); setInspection(null); setError('');}} onChoose={() => chooseFolder('processed_dir')} onBlur={() => {if (settings.processed_dir) void inspect();}} />
              <button className="button secondary" disabled={inspecting || !settings.processed_dir} onClick={() => void inspect()}>{inspecting ? <LoaderCircle className="spin" /> : <ScanSearch />}Validate TSV folder</button>
              {inspection?.processing_mode === 'jpk_tsv' && <p role="status">{inspection.tsv_validation.matched} / {inspection.tsv_validation.total} selected acquisitions matched</p>}
              {inspection?.processing_mode === 'jpk_tsv' && inspection.errors.map(message => <div className="import-alert error" role="alert" key={message}><XCircle /><span>{message}</span></div>)}
            </section> : <>
            {recipe && <RecipeEditor recipe={recipe} onChange={value => {setRecipe(value); setPreview(null);}} />}
            <div className="recipe-retention"><label><span>Raw curve storage</span><select value={settings.raw_retention ?? "managed"} onChange={e => setSettings({...settings, raw_retention: e.target.value as "managed" | "linked"})}><option value="managed">Managed copy in project</option><option value="linked">Link source JPK files</option></select></label>{settings.raw_retention === "linked" && <span className="muted">Reprocessing requires the source files to remain available.</span>}</div>
            </>}
            {error && <div className="import-alert error" role="alert">{error}</div>}
            <footer className="import-footer"><button className="button quiet" onClick={() => setStep("review")}><ArrowLeft />Back</button>{settings.processing_mode === 'jpk_tsv' ? <button className="button primary" disabled={inspecting || !settings.processed_dir || inspection?.processing_mode !== 'jpk_tsv' || !inspection.can_start || !settings.selected_collection_ids.length} onClick={() => startImport(false)}><Database />Import JPK TSVs</button> : <><button className="button quiet" disabled={previewing || inspecting} onClick={() => startImport(false)}>Import without processing</button><button className="button primary" disabled={!recipe || previewing || inspecting} onClick={() => previewCurves()}>{previewing ? <LoaderCircle className="spin" /> : <ScanSearch />}Preview curves</button></>}</footer>
          </div>}
          {step === "preview" && preview && <div className="import-preview-stage">
            <div className="import-heading"><span className="eyebrow">Batch preview</span><h1>Review curve processing</h1></div>
            <RecipePreviewPanel preview={preview} onInspect={previewCurves} busy={previewing} />
            <div className="recipe-preview-stats"><span>Source data {(preview.source_bytes / 1024 ** 2).toFixed(1)} MB</span>{settings.raw_retention === "managed" && <span>Estimated managed curve storage {(preview.estimated_managed_bytes / 1024 ** 2).toFixed(1)} MB</span>}</div>
            {error && <div className="import-alert error" role="alert">{error}</div>}
            <footer className="import-footer"><button className="button quiet" onClick={() => setStep("recipe")}><ArrowLeft />Edit recipe</button><button className="button quiet" onClick={() => startImport(false)}>Import without processing</button><button className="button primary" disabled={preview.blockers.length > 0 || !preview.examples.some(item => item.result.status === "done")} onClick={() => startImport(true)}><ArrowRight />Process {preview.n_curves.toLocaleString()} curves and import</button></footer>
          </div>}
          {step === "process" && <ProcessStep
            job={job}
            error={error}
            onCancel={async () => { if (jobId) setJob(await api.cancelImport(jobId)); }}
            onBack={() => setStep(discovery?.existing_project ? "omics" : "review")}
            onRetry={() => startImport()}
          />}
          {step === "register" && project && !tissueRegistration && <OmicsRegistration project={project} onTissue={() => setTissueRegistration(true)} onContinue={() => setStep('finish')} />}
          {step === "register" && project && tissueRegistration && <RegistrationStep
            project={project}
            onProject={setProject}
            onContinue={() => setTissueRegistration(false)}
          />}
          {step === "finish" && project && <FinishStep project={project} onFinish={onFinish} />}
        </main>
      </div>
    </div>
  );
}

function SourceStep({ settings, inspecting, error, onSettings, onChoose, onInspect, onClose }: {
  settings: ImportSettings;
  inspecting: boolean;
  error: string;
  onSettings: (settings: ImportSettings) => void;
  onChoose: () => void;
  onInspect: () => void;
  onClose: () => void;
}) {
  return <div className="import-card source-card">
    <div className="import-heading"><span className="eyebrow">Source</span><h1>Select the sample folder</h1></div>
    <label className="import-field"><span>Raw experiment folder</span><div className="import-path"><input value={settings.source_folder} onChange={(event) => onSettings({ ...settings, source_folder: event.target.value })} placeholder="/path/to/Colon" autoFocus /><button className="button secondary" onClick={onChoose}><FolderOpen /> Choose…</button></div></label>
    {!window.mechscapeDesktop && <p className="field-help">Paste an absolute folder path when running in a browser.</p>}
    {error && <div className="import-alert error" role="alert"><XCircle /> <span>{error}</span></div>}
    <footer className="import-footer"><button className="button quiet" onClick={onClose}>Cancel</button><button className="button primary large" disabled={!settings.source_folder.trim() || inspecting} onClick={onInspect}>{inspecting ? <LoaderCircle className="spin" /> : <ArrowRight />}Inspect folder</button></footer>
  </div>;
}

function ReviewStep({ inspection, settings, advanced, inspecting, error, onAdvanced, onSettings, onInspect, onChoose, onBack, onStart }: {
  inspection: ImportInspection;
  settings: ImportSettings;
  advanced: boolean;
  inspecting: boolean;
  error: string;
  onAdvanced: () => void;
  onSettings: (settings: ImportSettings) => void;
  onInspect: (changes?: Partial<ImportSettings>, moveForward?: boolean) => Promise<void>;
  onChoose: (field: "source_folder" | "tiling_folder" | "base_dir" | "qi_folder") => Promise<void>;
  onBack: () => void;
  onStart: () => void;
}) {
  return <div className="import-card review-card">
    <div className="import-heading"><span className="eyebrow">Review</span><h1>Review detected data</h1><p>Positions are imported even when fitted measurements are missing. Curve processing is configured in the next step.</p></div>
    {inspection.sample_binding && <section className="sample-import-context" aria-label="Sample identity"><strong>{inspection.sample_binding.sample.name} · {inspection.sample_binding.sample.study_name}</strong><span>{inspection.sample_binding.sample.tissue || "Tissue not specified"} · {inspection.sample_binding.sample.group || "Group unassigned"}</span><span>{inspection.sample_binding.sample.acquisitions.filter(source => source.modality !== "mechanomics").map(source => source.name).join(", ") || "Mechanomics only"}</span><span>Other acquisitions retain separate coordinate frames. Modality registration is pending.</span></section>}
    <div className="import-review-grid">
      <section className="import-section">
        <h2>Project</h2>
        <label className="import-field"><span>Project name</span><input value={settings.sample_id} onChange={(event) => onSettings({ ...settings, sample_id: event.target.value })} onBlur={() => { if (settings.sample_id !== inspection.sample_id) void onInspect(); }} /></label>
        <div className="destination-row"><HardDrive /><span><small>Sample project</small><strong title={inspection.project_root}>{inspection.project_root}</strong><small title={inspection.destination}>{inspection.destination}</small></span>{inspection.resumable && <em>Resume</em>}</div>
      </section>
      <section className="import-section">
        <h2>Detected inputs</h2>
        <div className="detection-grid">
          <Detection icon={<ImageIcon />} value={inspection.n_tiles} label="Optical tiles" />
          <Detection icon={<Layers3 />} value={inspection.n_scan_collections} label="Scan collections" />
          <Detection icon={<Microscope />} value={inspection.n_scan_acquisitions} label="Acquisitions" />
          <Detection icon={<LocateFixed />} value={inspection.n_scan_positioned} label="Positioned scans" />
          <Detection icon={<Database />} value={inspection.n_scan_processed} label="Processed scans" />
          <Detection icon={<ScanSearch />} value={inspection.n_scan_pixels} label="Pixel niches" />
        </div>
        {inspection.estimated_gb !== null && <p className="estimate-copy">Estimated merge memory: <strong>{inspection.estimated_gb.toFixed(2)} GB</strong>{inspection.canvas_px ? ` · ${inspection.canvas_px[0].toLocaleString()} × ${inspection.canvas_px[1].toLocaleString()} px` : ""}</p>}
      </section>
    </div>

    <section className="import-section scan-collection-review">
      <div className="section-title"><h2>AFM scan collections</h2><span>{settings.selected_collection_ids.length} included</span></div>
      <p className="field-help">Sampling is measured from pixel coordinates. Folder names are retained only as source labels.</p>
      <div className="scan-collection-cards">{inspection.scan_collections.map((collection) => {
        const included = settings.selected_collection_ids.includes(collection.id);
        const override = settings.collection_overrides[collection.id] ?? {};
        return <article className={`scan-collection-card ${included ? "included" : "excluded"}`} key={collection.id}>
          <label className="scan-collection-toggle"><input type="checkbox" checked={included} onChange={(event) => {
            const selected_collection_ids = event.target.checked
              ? [...settings.selected_collection_ids, collection.id]
              : settings.selected_collection_ids.filter((id) => id !== collection.id);
            if (settings.processing_mode === 'jpk_tsv' && selected_collection_ids.length) void onInspect({selected_collection_ids});
            else onSettings({...settings, selected_collection_ids});
          }} /><span><strong>{override.label || collection.label}</strong><small>{collection.source_label}</small></span></label>
          <div className="scan-collection-metrics">
            <span>{collection.n_acquisitions} scans</span><span>{collection.n_pixels.toLocaleString()} pixels</span>
            <span>{collection.grid_x}×{collection.grid_y} grid</span>
            <span>{formatSampling(collection.sampling_x_um, collection.sampling_y_um)} measured</span>
            <span>{collection.n_processed}/{collection.n_acquisitions} processed</span>
          </div>
          <div className="scan-collection-edit">
            <label>Display label<input value={override.label ?? collection.label} onChange={(event) => onSettings({ ...settings, collection_overrides: { ...settings.collection_overrides, [collection.id]: { ...override, label: event.target.value } } })} /></label>
            <label>Method<select value={override.method ?? collection.method} onChange={(event) => onSettings({ ...settings, collection_overrides: { ...settings.collection_overrides, [collection.id]: { ...override, method: event.target.value } } })}><option value="qi">QI</option><option value="microrheology">Microrheology</option><option value="force_map">Force map</option></select></label>
          </div>
          {Array.from(new Set(collection.warnings)).map((warning) => <div className="collection-warning" key={warning}><TriangleAlert />{warning}</div>)}
        </article>;
      })}</div>
    </section>

    {inspection.errors.map((message) => <div className="import-alert error" role="alert" key={message}><XCircle /><span>{message}</span></div>)}
    {inspection.warnings.map((message) => <div className="import-alert warning" key={message}><TriangleAlert /><span>{message}</span></div>)}
    {error && <div className="import-alert error" role="alert"><XCircle /><span>{error}</span></div>}

    <button className="advanced-button" onClick={onAdvanced} aria-expanded={advanced}><Settings2 /> Scientific settings <span>{advanced ? "Hide" : "Show"}</span></button>
    {advanced && <section className="advanced-panel">
      <PathField label="Optical tiling folder" value={settings.tiling_folder} onValue={(value) => onSettings({ ...settings, tiling_folder: value })} onChoose={() => onChoose("tiling_folder")} onBlur={() => { if (settings.tiling_folder !== inspection.tiling_folder) void onInspect(); }} />
      <PathField label="AFM base folder" value={settings.base_dir} onValue={(value) => onSettings({ ...settings, base_dir: value })} onChoose={() => onChoose("base_dir")} onBlur={() => { if (settings.base_dir !== inspection.base_dir) void onInspect(); }} />
      <div className="advanced-grid">
        <label className="import-field"><span>Image resolution</span><select value={settings.output_resolution} onChange={(event) => void onInspect({ output_resolution: event.target.value as ImportSettings["output_resolution"] })}><option value="auto">Full (auto)</option><option value="half">Half</option><option value="quarter">Quarter</option></select></label>
        <label className="import-field"><span>Tile overlaps</span><select value={settings.overlap_handling} onChange={(event) => void onInspect({ overlap_handling: event.target.value as ImportSettings["overlap_handling"] })}><option value="last">Use last tile</option><option value="first">Use first tile</option><option value="average">Average tiles</option></select></label>
        <label className="import-field"><span>Tile rotation</span><select value={settings.tile_rotation_deg === null ? "metadata" : String(settings.tile_rotation_deg)} onChange={(event) => onSettings({ ...settings, tile_rotation_deg: event.target.value === "metadata" ? null : Number(event.target.value) })}><option value="270">270°</option><option value="180">180°</option><option value="90">90°</option><option value="0">0°</option><option value="metadata">Use metadata</option></select></label>
        <label className="import-field"><span>Aggregate curves</span><select value={settings.aggregate} onChange={(event) => onSettings({ ...settings, aggregate: event.target.value as ImportSettings["aggregate"] })}><option value="median">Median</option><option value="mean">Mean</option></select></label>
      </div>
      <div className="option-row"><label><input type="checkbox" checked={settings.use_gpu} onChange={(event) => onSettings({ ...settings, use_gpu: event.target.checked })} /> Use GPU when available</label><label><input type="checkbox" checked={settings.apply_rotation} onChange={(event) => onSettings({ ...settings, apply_rotation: event.target.checked })} /> Apply tile rotation</label></div>
    </section>}
    <footer className="import-footer"><button className="button quiet" onClick={onBack}><ArrowLeft /> Back</button><button className="button primary large" disabled={!inspection.can_start || inspecting || settings.selected_collection_ids.length === 0} onClick={onStart}><ArrowRight />Configure processing</button></footer>
  </div>;
}

function ProcessStep({ job, error, onCancel, onBack, onRetry }: {
  job: JobStatus | null;
  error: string;
  onCancel: () => void;
  onBack: () => void;
  onRetry: () => void;
}) {
  const steps = (job?.metrics.steps as Array<{ id: string; label: string; status: string; seconds?: number; current?: number; total?: number }> | undefined) ?? [];
  const failed = job?.status === "failed" || Boolean(error && !job);
  const cancelled = job?.status === "cancelled";
  return <div className="import-card process-card">
    <div className="import-heading"><span className="eyebrow">Process</span><h1>{failed ? "Import stopped" : cancelled ? "Import cancelled" : "Building the project"}</h1><p>{failed ? "Your raw data was not changed. The completed staging work is kept so you can correct the issue and resume." : cancelled ? "Completed work is retained and can be resumed later." : "You can leave this window open while MechScape processes the image and niche positions."}</p></div>
    <div className="process-list">{steps.length ? steps.map((item) => <div className={`process-row ${item.status}`} key={item.id}><StepState status={item.status} /><span><strong>{item.label}</strong><small>{processStatus(item.status)}{item.current && item.total ? ` · ${item.current} of ${item.total}` : ""}{item.seconds !== undefined ? ` · ${formatDuration(item.seconds)}` : ""}</small></span></div>) : <div className="process-row running"><LoaderCircle className="spin" /><span><strong>Starting import</strong><small>Preparing the background job</small></span></div>}</div>
    {job?.metrics.resumed === true && <div className="import-alert info"><RotateCcw /><span>Existing compatible work is being reused.</span></div>}
    {(error || job?.error) && <details className="import-error-details" open><summary>{error || firstLine(job?.error)}</summary>{job?.error && <pre>{job.error}</pre>}</details>}
    <footer className="import-footer">{failed || cancelled ? <><button className="button quiet" onClick={onBack}><ArrowLeft /> Review settings</button><button className="button primary large" onClick={onRetry}><RotateCcw /> Resume import</button></> : <><span className="elapsed-copy">Elapsed {formatDuration(job?.seconds ?? 0)}</span><button className="button quiet" disabled={!job} onClick={onCancel}>Cancel safely</button></>}</footer>
  </div>;
}

function RegistrationStep({ project, onProject, onContinue }: {
  project: ProjectSummary;
  onProject: (project: ProjectSummary) => void;
  onContinue: () => void;
}) {
  const [coordSystem, setCoordSystem] = useState<"stage_um" | "registered">(project.registered ? "registered" : "stage_um");
  const [landmarks, setLandmarks] = useState<LandmarkPair[]>([]);
  const [channel, setChannel] = useState(project.channels[0] ?? "");
  const [selection, setSelection] = useState(new Set<string>());
  const [selectedSite, setSelectedSite] = useState<string | null>(null);
  const [tool, setTool] = useState<SelectionTool>("pan");
  const [, setSites] = useState<SitesCollection | null>(null);
  const [scanCatalog, setScanCatalog] = useState<ScanCatalog>({ schema_version: "", collections: project.scan_collections, acquisitions: [], channel_specs: project.channel_specs, frequencies_hz: project.frequencies_hz, warnings: [], coordinate_system: "stage_um" });
  const activeCollectionId = scanCatalog.collections[0]?.id ?? "";
  const scanFrequency = scanCatalog.collections[0]?.frequencies_hz[0];
  useEffect(() => {
    if (!project.n_scan_collections) return;
    api.scanCollections(project.key, coordSystem).then(setScanCatalog).catch(() => undefined);
  }, [coordSystem, project.key, project.n_scan_collections]);
  const applySelection = (ids: string[], mode: SelectionMode) => {
    setSelection((current) => {
      const next = mode === "replace" ? new Set<string>() : new Set(current);
      ids.forEach((id) => mode === "subtract" ? next.delete(id) : next.add(id));
      return next;
    });
  };
  const refresh = async () => onProject(await api.project(project.key));
  return <div className="registration-step">
    <div className="registration-guide"><div><span className="eyebrow">Register</span><h1>Align image and niches</h1><p>Click a landmark on the tissue image, then its matching measurement niche. Add at least three pairs and apply the registration.</p></div><div className={`registration-state ${project.registered ? "done" : ""}`}>{project.registered ? <CheckCircle2 /> : <TriangleAlert />}<span><strong>{project.registered ? "Registration saved" : "Optional step"}</strong><small>{project.registered ? "The registered coordinate system is ready." : "You can skip this and register later in Explore."}</small></span></div><button className="button primary" onClick={onContinue}>{project.registered ? "Continue" : "Skip for now"}<ArrowRight /></button></div>
    <div className="wizard-canvas"><Canvas projectKey={project.key} coordSystem={coordSystem} onCoordSystem={setCoordSystem} landmarks={landmarks} onLandmarks={setLandmarks} registered={project.registered} readOnly={false} onRegistered={refresh} channel={channel} onChannel={setChannel} selection={selection} onSelection={applySelection} selectedSite={selectedSite} onSelectedSite={setSelectedSite} onHoverSite={() => undefined} tool={tool} onTool={setTool} scale="linear" clip={[2, 98]} imageOpacity={0.78} pointSize={7} showImage showSites qiRois={null} showQiRois={false} selectedQi={null} onSelectedQi={() => undefined} qiOverlay={null} showQiOverlay={false} scanCatalog={scanCatalog} activeCollectionId={activeCollectionId} scanFrequency={scanFrequency} showScans onSites={setSites} initialRegistrationMode /></div>
  </div>;
}

function FinishStep({ project, onFinish }: { project: ProjectSummary; onFinish: (project: ProjectSummary, mode: FinishMode) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const valuedSites = project.n_sites_with_values ?? 0;
  const hasValues = valuedSites > 0;
  const complete = async (mode: FinishMode) => {
    setBusy(true);
    try { await onFinish(project, mode); } finally { setBusy(false); }
  };
  return <div className="import-card finish-card">
    <div className="finish-mark"><Check /></div>
    <div className="import-heading"><span className="eyebrow">Import complete</span><h1>{project.sample_id} is ready</h1><p>The raw folder remains unchanged. The project can be reopened from its destination at any time.</p></div>
    <div className="finish-stats"><div><strong>{project.n_sites.toLocaleString()}</strong><span>Pixel niches</span></div><div><strong>{project.n_scan_collections.toLocaleString()}</strong><span>Collections</span></div><div><strong>{project.n_scan_acquisitions.toLocaleString()}</strong><span>Scans</span></div><div><strong>{project.frequencies_hz.length || "—"}</strong><span>Frequencies</span></div><div><strong>{project.registered ? "Yes" : "Later"}</strong><span>Tissue registration</span></div></div>
    {!hasValues && <div className="import-alert warning"><TriangleAlert /><span>Niche positions are ready, but analysis needs fitted measurement values. Fit the missing measurements from Explore or Process first.</span></div>}
    {!project.registered && <div className="import-alert info"><Circle /><span>Tissue-image registration is pending. Saved omics registrations are retained; Explore uses stage coordinates.</span></div>}
    <div className="finish-actions"><button className="finish-action" onClick={() => complete("explore")} disabled={busy}><Layers3 /><span><strong>Explore experiment</strong><small>Inspect the image, niches, curves, and groups</small></span><ArrowRight /></button><button className="finish-action" onClick={() => complete("analyze")} disabled={busy || !hasValues} title={hasValues ? "Open guided analysis" : "Fitted values are required for analysis"}><Database /><span><strong>Start analysis</strong><small>{hasValues ? "Compare groups and run spatial statistics" : "Available after measurements are fitted"}</small></span><ArrowRight /></button></div>
  </div>;
}

function Detection({ icon, value, label }: { icon: React.ReactNode; value: number; label: string }) {
  return <div className="detection-item"><span>{icon}</span><strong>{value.toLocaleString()}</strong><small>{label}</small></div>;
}

function formatSampling(x: number, y: number) {
  const number = (value: number) => Number(value.toFixed(2)).toLocaleString();
  return Math.abs(x - y) <= Math.max(0.000001, Math.max(x, y) * 0.01)
    ? `${number(x)} µm`
    : `${number(x)} × ${number(y)} µm`;
}

function PathField({ label, value, onValue, onChoose, onBlur }: { label: string; value: string; onValue: (value: string) => void; onChoose: () => void; onBlur: () => void }) {
  return <label className="import-field"><span>{label}</span><div className="import-path"><input value={value} onChange={(event) => onValue(event.target.value)} onBlur={onBlur} /><button className="button secondary" onClick={onChoose} type="button"><FolderOpen /> Choose…</button></div></label>;
}

function StepState({ status }: { status: string }) {
  if (status === "done" || status === "skipped") return <CheckCircle2 />;
  if (status === "failed") return <XCircle />;
  if (status === "running") return <LoaderCircle className="spin" />;
  return <Circle />;
}

function processStatus(status: string) {
  if (status === "done") return "Complete";
  if (status === "skipped") return "Reused existing result";
  if (status === "failed") return "Stopped with an error";
  if (status === "running") return "In progress";
  if (status === "cancelled") return "Cancelled";
  return "Waiting";
}

function formatDuration(seconds: number) {
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))}s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes}m ${Math.round(seconds % 60)}s`;
}

function firstLine(value: string | null | undefined) {
  return value?.split("\n")[0] ?? "Import failed";
}

function cleanError(cause: unknown) {
  return String(cause).replace(/^Error:\s*/, "");
}
