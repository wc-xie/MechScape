import { useEffect, useState } from "react";
import { AnalysisRun, api } from "../../api/client";

/** Render host-owned tables; custom Python never supplies renderer code. */
export function SdkAnalysisResult({ projectKey, run }: { projectKey: string; run: AnalysisRun }) {
  const [version, setVersion] = useState<string | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let stopped = false;
    setVersion(null); setError("");
    api.sdkRuns(projectKey).then(records => {
      if (!stopped) setVersion(records.find(record => record.id === run.id)?.operation_version ?? null);
    }).catch(cause => { if (!stopped) setError(String(cause)); });
    return () => { stopped = true; };
  }, [projectKey, run.id]);
  const tables = (run.result.tables ?? {}) as Record<string, Array<Record<string, unknown>>>;
  const units = (run.result.units ?? {}) as Record<string, string>;
  return <div className="sdk-results">
    <p>Saved Python analysis · <code>{run.kind}{version ? `@${version}` : ""}</code></p>
    <p>To rerun, register this operation{version ? ` at version ${version}` : " with its recorded version"} in a Python SDK session.</p>
    {error && <div className="panel-error">Version details unavailable: {error}</div>}
    {Object.entries(tables).map(([name, records]) => {
      const columns = Array.from(new Set(records.flatMap(row => Object.keys(row))));
      return <section key={name}><h3>{name}</h3><div className="analysis-table-wrap"><table className="data-table"><thead><tr>{columns.map(column => <th key={column}>{column}{units[column] ? ` (${units[column]})` : ""}</th>)}</tr></thead><tbody>{records.slice(0, 200).map((row, index) => <tr key={index}>{columns.map(column => <td key={column}>{cell(row[column])}</td>)}</tr>)}</tbody></table></div>{records.length > 200 && <small>Showing 200 of {records.length.toLocaleString()} rows.</small>}</section>;
    })}
    <pre className="json-result">{JSON.stringify(run.result.values ?? {}, null, 2)}</pre>
  </div>;
}

function cell(value: unknown) {
  return value == null ? "Missing" : typeof value === "object" ? JSON.stringify(value) : String(value);
}
