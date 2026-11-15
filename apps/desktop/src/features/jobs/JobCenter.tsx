import { Activity, Ban, CheckCircle2, CircleAlert, Clock3, X } from "lucide-react";
import { JobStatus, api } from "../../api/client";

export function JobCenter({ projectKey, jobs, onClose, onChange }: {
  projectKey: string;
  jobs: JobStatus[];
  onClose: () => void;
  onChange: () => void;
}) {
  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.currentTarget === event.target) onClose(); }}>
      <section className="job-center" role="dialog" aria-modal="true" aria-labelledby="job-center-title">
        <header><div><span className="eyebrow">Background activity</span><h2 id="job-center-title">Job center</h2></div><button className="icon-button" title="Close" aria-label="Close" onClick={onClose}><X /></button></header>
        <div className="job-list">
          {jobs.length ? jobs.map((job) => <article key={job.id}>
            <span className={`job-icon ${job.status}`}>{job.status === "running" || job.status === "queued" ? <Activity className="spin" /> : job.status === "done" || job.status === "skipped" ? <CheckCircle2 /> : job.status === "cancelled" ? <Ban /> : <CircleAlert />}</span>
            <div><strong>{readable(job.stage)}</strong><small><Clock3 /> {job.seconds.toFixed(1)} s · {job.status}</small>{job.error && <pre>{job.error.split("\n")[0]}</pre>}</div>
            {(job.status === "running" || job.status === "queued") && <button className="button quiet compact" disabled={job.cancel_requested} onClick={async () => { await api.cancelJob(projectKey, job.id); onChange(); }}>{job.cancel_requested ? "Cancelling" : "Cancel"}</button>}
          </article>) : <div className="analysis-empty"><Activity /><strong>No jobs in this session</strong></div>}
        </div>
      </section>
    </div>
  );
}

function readable(value: string) {
  return value.replaceAll("_", " ").replaceAll(":", " · ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
