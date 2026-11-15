import { Activity, CheckCircle2, Clock3, FileArchive, FlaskConical, RotateCcw, Waypoints } from "lucide-react";
import { AnalysisRun, FitRun, JobStatus, ProjectSummary } from "../../api/client";
import { SdkWorkflowHistory } from "./SdkWorkflowHistory";

export function HistoryWorkspace({ summary, fits, analyses, jobs }: {
  summary: ProjectSummary;
  fits: FitRun[];
  analyses: AnalysisRun[];
  jobs: JobStatus[];
}) {
  const items = [
    ...Object.entries(summary.stages).flatMap(([name, stage]) => stage.runs ? [{ id: `stage-${name}`, type: "Processing", name: readable(name), status: "done", date: "Recorded in project provenance", icon: Waypoints }] : []),
    ...fits.map((fit) => ({ id: fit.id, type: "Fit version", name: `Niche ${fit.site_id}`, status: fit.status, date: fit.created_at, icon: FlaskConical })),
    ...analyses.map((analysis) => ({ id: analysis.id, type: "Analysis", name: analysis.name, status: analysis.status, date: analysis.created_at, icon: Activity })),
    ...jobs.filter((job) => job.status === "failed" || job.status === "cancelled").map((job) => ({ id: job.id, type: "Job", name: readable(job.stage), status: job.status, date: `${job.seconds.toFixed(1)} seconds`, icon: RotateCcw })),
  ].reverse();
  return (
    <div className="history-workspace">
      <header className="workspace-section-header inline"><div><span className="eyebrow">Immutable record</span><h1>Project history</h1><p>Processing runs, registrations, fit versions, analyses, and recoverable failures.</p></div><div className="history-summary"><CheckCircle2 /><span><strong>{items.length}</strong> recorded versions</span></div></header>
      <div className="history-columns"><section className="timeline"><h2>Timeline</h2>{items.length ? items.map(({ id, type, name, status, date, icon: Icon }) => <article key={id}><span className="timeline-icon"><Icon /></span><div><span className="eyebrow">{type}</span><strong>{name}</strong><small>{date.includes("T") ? new Date(date).toLocaleString() : date}</small></div><span className={`run-status ${status}`}>{status}</span></article>) : <div className="analysis-empty"><Clock3 /><span>No versioned operations yet.</span></div>}</section>
      <aside className="snapshot-history"><FileArchive /><h2>Portable state</h2><p>Snapshots include data, workspace state, selections, fit versions, analysis recipes, and provenance.</p><dl><div><dt>Project</dt><dd>{summary.sample_id}</dd></div><div><dt>Mode</dt><dd>{summary.read_only ? "Read-only snapshot" : "Editable"}</dd></div><div><dt>Registration</dt><dd>{summary.registered ? "Active" : "Not registered"}</dd></div></dl></aside></div>
      <SdkWorkflowHistory projectKey={summary.key} />
    </div>
  );
}

function readable(value: string) {
  return value.replaceAll("_", " ").replaceAll(":", " · ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
