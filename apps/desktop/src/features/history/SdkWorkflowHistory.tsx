import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Contract } from "../../api/generated";

export function SdkWorkflowHistory({ projectKey }: { projectKey: string }) {
  const [runs, setRuns] = useState<Contract<"PublicRunRecord">[]>([]);
  const [available, setAvailable] = useState(new Map<string, string>());
  const [error, setError] = useState("");
  useEffect(() => {
    let stopped = false;
    Promise.all([api.sdkRuns(projectKey), api.capabilities()]).then(([records, catalog]) => {
      if (stopped) return;
      setRuns(records.filter(run => run.operation === "project.pipeline"));
      setAvailable(new Map(catalog.operations.map(operation => [operation.id, operation.version])));
    }).catch(cause => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [projectKey]);
  if (error) return <div className="panel-error">Workflow history unavailable: {error}</div>;
  if (!runs.length) return null;
  return <section className="sdk-workflow-history"><h2>Recorded Python workflows</h2>{runs.map(run => {
    const steps = (run.parameters.steps ?? []) as Array<{ id: string; operation: string; operation_version?: string }>;
    return <article key={run.id}><h3>{String(run.parameters.name ?? "Pipeline")} · {run.status}</h3><table className="data-table"><thead><tr><th>Step</th><th>Operation</th><th>Required version</th><th>Rerun</th></tr></thead><tbody>{steps.map(step => <tr key={step.id}><td>{step.id}</td><td><code>{step.operation}</code></td><td>{step.operation_version ?? "Recorded in provenance"}</td><td>{available.get(step.operation) === step.operation_version ? "Available" : "Register the required operation in Python"}</td></tr>)}</tbody></table></article>;
  })}</section>;
}
