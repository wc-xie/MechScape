import { useState } from "react";
import { api } from "../../api/client";

export function RecoveryDialog({ path, onClose, onRecovered }: { path: string; onClose: () => void; onRecovered: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const restore = async () => {
    setBusy(true); setError("");
    try { await api.recoverProject(path); await onRecovered(); }
    catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };
  return <div className="modal-backdrop"><section className="plugin-manager" role="dialog" aria-modal="true" aria-labelledby="recovery-title">
    <header><h2 id="recovery-title">Restore interrupted project</h2></header>
    <p>The previous write did not finish. Restore the last saved state before opening this project.</p>
    <p>Vendor source files are preserved. The unfinished operation can be retried after restoration.</p>
    <code>{path}</code>
    {error && <div className="panel-error" role="alert">{error}</div>}
    <footer><button className="button secondary" onClick={onClose} disabled={busy}>Cancel</button><button autoFocus className="button primary" onClick={() => void restore()} disabled={busy}>{busy ? "Restoring…" : "Restore last saved state"}</button></footer>
  </section></div>;
}
