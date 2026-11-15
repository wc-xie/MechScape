import { useState } from "react";
import { api } from "../../api/client";

export function QcViewer({ projectKey, stages }: { projectKey: string; stages: string[] }) {
  const known = ["tilt_merge", "build_layer", "register"].filter((s) => stages.includes(s));
  const [active, setActive] = useState(known[known.length - 1] ?? "");

  return (
    <>
      <h2>QC reports</h2>
      {known.length === 0 && <p className="muted">Run a stage to generate its QC report.</p>}
      <div className="row" style={{ flexWrap: "wrap", gap: 4 }}>
        {known.map((s) => (
          <button
            key={s}
            className={s === active ? "" : "ghost"}
            onClick={() => setActive(s)}
            style={{ fontSize: 11, padding: "3px 8px" }}
          >
            {s}
          </button>
        ))}
      </div>
      {active && (
        <>
          <iframe key={active} src={api.qcUrl(projectKey, active)} title={`${active} QC`} style={{ marginTop: 8 }} />
          <a
            href={api.qcUrl(projectKey, active)}
            target="_blank"
            rel="noreferrer"
            className="muted"
            style={{ fontSize: 11 }}
          >
            open full report ↗
          </a>
        </>
      )}
    </>
  );
}
