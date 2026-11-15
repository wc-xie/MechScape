import { useEffect, useRef, useState } from "react";
import { FolderOpen } from "lucide-react";
import { api, JobStatus, ProjectSummary } from "../../api/client";
import { PreprocessingPanel } from "../preprocessing/PreprocessingPanel";

const STAGES = ["tilt_merge", "build_layer", "import_qi", "register"] as const;
type Stage = (typeof STAGES)[number];

const LABELS: Record<Stage, string> = {
  tilt_merge: "1 · Tilt merge",
  build_layer: "2 · Layer generator",
  import_qi: "3 · Import high-resolution QI",
  register: "4 · Coordinate registration",
};

export function PipelinePanel({
  summary,
  onChange,
}: {
  summary: ProjectSummary;
  onChange: () => void;
}) {
  const [config, setConfig] = useState<Record<string, any>>({});
  const [jobs, setJobs] = useState<Record<Stage, JobStatus | null>>({
    tilt_merge: null,
    build_layer: null,
    import_qi: null,
    register: null,
  });
  const sockets = useRef<Record<string, WebSocket>>({});

  useEffect(() => {
    api.config(summary.key).then((c) => setConfig(c as Record<string, any>)).catch(() => {});
  }, [summary.key]);

  const run = async (stage: Stage, force = false) => {
    try {
      const { job_id } = await api.runStage(summary.key, stage, { config: config[stage], force });
      setJobs((j) => ({ ...j, [stage]: { ...(j[stage] as JobStatus), id: job_id, status: "running" } as JobStatus }));
      const ws = api.jobSocket(summary.key, job_id);
      sockets.current[stage] = ws;
      ws.onmessage = (ev) => {
        const data = JSON.parse(ev.data);
        if (data.heartbeat) return;
        setJobs((j) => ({ ...j, [stage]: { ...(j[stage] as any), ...data } }));
        if (["done", "skipped", "failed", "cancelled"].includes(data.status)) {
          ws.close();
          onChange();
        }
      };
      ws.onerror = async () => {
        // fall back to polling
        for (let i = 0; i < 120; i++) {
          const st = await api.job(summary.key, job_id);
          setJobs((j) => ({ ...j, [stage]: st }));
          if (["done", "skipped", "failed", "cancelled"].includes(st.status)) {
            onChange();
            break;
          }
          await new Promise((r) => setTimeout(r, 1000));
        }
      };
    } catch (e) {
      setJobs((j) => ({ ...j, [stage]: { status: "failed", error: String(e) } as JobStatus }));
    }
  };

  return (
    <>
      <div className="panel-heading block-heading"><div><span className="eyebrow">Process</span><h2>Pipeline</h2></div></div>
      <PreprocessingPanel summary={summary} onChange={onChange} />
      {STAGES.map((stage) => {
        const prov = summary.stages[stage];
        const job = jobs[stage];
        const status =
          job?.status ?? (prov?.runs ? "done" : "pending");
        const configured = stage === "register" ? true : !!config[stage];
        return (
          <div className="card" key={stage}>
            <h3>
              {LABELS[stage]}
              <span className={`badge ${status}`}>{status}</span>
            </h3>
            {stage === "register" ? (
              <p className="muted">
                Pick landmarks on the canvas, then Apply registration there. Or run{" "}
                <code>manual</code> with an offset.
              </p>
            ) : (
              <StageForm
                stage={stage}
                value={config[stage] ?? {}}
                onChange={(v) => setConfig((c) => ({ ...c, [stage]: v }))}
              />
            )}
            {job?.error && <p className="err">{job.error}</p>}
            {stage === "import_qi" && job?.status === "running" && Number((job as any).total) > 0 && <div className="qi-stage-progress"><progress value={Number((job as any).current ?? 0)} max={Number((job as any).total)} /><span>{Number((job as any).current ?? 0)} / {Number((job as any).total)} · {(job as any).label ?? "QI ROI"}</span></div>}
            {job?.metrics && Object.keys(job.metrics).length > 0 && (
              <div style={{ marginTop: 4 }}>
                {Object.entries(job.metrics)
                  .filter(([k]) => !["qc_report", "residuals_px", "channels"].includes(k))
                  .slice(0, 6)
                  .map(([k, v]) => (
                    <div className="kv" key={k}>
                      <span>{k}</span>
                      <span>{String(v)}</span>
                    </div>
                  ))}
              </div>
            )}
            {stage !== "register" && (
              <div className="row" style={{ marginTop: 8 }}>
                <button disabled={summary.read_only || !configured || status === "running"} onClick={() => run(stage)}>
                  {status === "running" ? "Running" : "Run stage"}
                </button>
                <button className="ghost" disabled={summary.read_only || !configured || status === "running"} onClick={() => run(stage, true)}>
                  Force
                </button>
                {status === "running" && job?.id && <button className="ghost" onClick={() => api.cancelJob(summary.key, job.id).then(onChange).catch(() => undefined)}>Cancel</button>}
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}

function StageForm({
  stage,
  value,
  onChange,
}: {
  stage: Stage;
  value: Record<string, any>;
  onChange: (v: Record<string, any>) => void;
}) {
  const set = (k: string, v: any) => onChange({ ...value, [k]: v });
  if (stage === "tilt_merge") {
    return (
      <>
        <FolderField
          label="tiling folder"
          value={value.tiling_folder ?? ""}
          onChange={(path) => set("tiling_folder", path)}
        />
        <label>overlap</label>
        <select value={value.overlap_handling ?? "last"} onChange={(e) => set("overlap_handling", e.target.value)}>
          <option>last</option>
          <option>first</option>
          <option>average</option>
        </select>
        <label>output resolution</label>
        <select value={value.output_resolution ?? "auto"} onChange={(e) => set("output_resolution", e.target.value)}>
          <option>auto</option>
          <option>half</option>
          <option>quarter</option>
        </select>
      </>
    );
  }
  if (stage === "import_qi") {
    return (
      <>
        <FolderField
          label="High-resolution QI folder"
          value={value.qi_folder ?? ""}
          onChange={(path) => set("qi_folder", path)}
        />
        <label className="row" style={{ gap: 6 }}><input type="checkbox" style={{ width: "auto" }} checked={value.include_topography !== false} onChange={(event) => set("include_topography", event.target.checked)} />Topography and instrument channels</label>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" style={{ width: "auto" }} checked={value.include_processed !== false} onChange={(event) => set("include_processed", event.target.checked)} />Processed mechanical channels</label>
        <p className="muted">Imports compact images only. Raw QI curves are never copied or fitted automatically.</p>
      </>
    );
  }
  return (
    <>
      <FolderField
        label="base dir (JPK files)"
        value={value.base_dir ?? ""}
        onChange={(path) => set("base_dir", path)}
      />
      <label className="row" style={{ gap: 6 }}>
        <input
          type="checkbox"
          style={{ width: "auto" }}
          checked={!!value.run_fitting}
          onChange={(e) => set("run_fitting", e.target.checked)}
        />
        run fitting inline when a TSV is missing
      </label>
    </>
  );
}

function FolderField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (path: string) => void;
}) {
  const chooseFolder = async () => {
    const selected = await window.mechscapeDesktop?.openPath("folder", value || undefined);
    if (selected) onChange(selected);
  };

  return (
    <>
      <label>{label}</label>
      <div className="path-picker">
        <input value={value} onChange={(event) => onChange(event.target.value)} />
        {window.mechscapeDesktop && (
          <button type="button" className="ghost path-picker-button" onClick={chooseFolder} aria-label={`Choose ${label}`}>
            <FolderOpen />
            Choose…
          </button>
        )}
      </div>
    </>
  );
}
