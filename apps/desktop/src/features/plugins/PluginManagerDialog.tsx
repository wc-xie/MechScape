import { useCallback, useEffect, useState } from "react";
import { PackagePlus, Plug, Trash2, X } from "lucide-react";
import { InstalledPlugin, PluginCatalog, ProjectPlugins, api } from "../../api/client";

export function PluginManagerDialog({ projectKey, readOnly, onClose }: {
  projectKey: string | null;
  readOnly: boolean;
  onClose: () => void;
}) {
  const [catalog, setCatalog] = useState<PluginCatalog | null>(null);
  const [project, setProject] = useState<ProjectPlugins | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    const [nextCatalog, nextProject] = await Promise.all([
      api.plugins(),
      projectKey ? api.projectPlugins(projectKey) : Promise.resolve(null),
    ]);
    setCatalog(nextCatalog);
    setProject(nextProject);
  }, [projectKey]);

  useEffect(() => {
    void refresh().catch((cause) => setError(String(cause)));
  }, [refresh]);

  const install = async () => {
    const path = await window.mechscapeDesktop?.openPath("plugin");
    if (!path) return;
    setBusy(true);
    setError("");
    try {
      await api.installPlugin(path);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (item: InstalledPlugin) => {
    if (!window.confirm(`Remove ${item.name} ${item.version}? Saved project data and results will remain.`)) return;
    setBusy(true);
    setError("");
    try {
      await api.removePlugin(item.id, item.version);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  };

  const setEnabled = async (item: InstalledPlugin, enabled: boolean) => {
    if (!projectKey) return;
    setBusy(true);
    setError("");
    try {
      await api.configureProjectPlugin(projectKey, item.id, item.version, enabled);
      await refresh();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  };

  return <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="plugin-manager" role="dialog" aria-modal="true" aria-labelledby="plugin-manager-title">
      <header><div><span className="eyebrow">Settings</span><h2 id="plugin-manager-title"><Plug /> Plugins</h2></div><button className="icon-button" title="Close" aria-label="Close" onClick={onClose}><X /></button></header>
      <div className="plugin-manager-toolbar"><span>{catalog?.plugins.filter((item) => !item.built_in).length ?? 0} installed · {catalog?.plugins.filter((item) => item.built_in).length ?? 0} bundled</span><button className="button secondary" disabled={busy || !window.mechscapeDesktop} onClick={install}><PackagePlus /> Install package</button></div>
      {catalog && !catalog.sandbox.available && <div className="plugin-sandbox-state" role="status"><strong>Third-party execution unavailable</strong><span>{catalog.sandbox.reason}</span></div>}
      {error && <p className="panel-error" role="alert">{error}</p>}
      <div className="plugin-list">
        {catalog?.plugins.length ? catalog.plugins.map((item) => {
          const identity = `${item.id}@${item.version}`;
          const enabled = project?.enabled.includes(identity) ?? false;
          return <article className="plugin-item" key={identity}>
            <div className="plugin-item-head"><div><strong>{item.name}</strong><small>{item.built_in ? item.publisher : `Claimed publisher: ${item.publisher}`} · {item.version}</small></div><span className="plugin-health">{item.health}</span></div>
            <p>{item.capabilities.map((capability) => capability.name).join(", ")}</p>
            <dl><div><dt>Capabilities</dt><dd>{item.capabilities.map((capability) => capability.kind).join(", ")}</dd></div><div><dt>Permissions</dt><dd>{item.permissions.length ? item.permissions.join(", ") : "None requested"}</dd></div><div><dt>Platforms</dt><dd>{item.platforms.join(", ")}</dd></div></dl>
            <small className="plugin-reason">{item.health_reason}</small>
            <footer>{item.built_in ? <span>Bundled capability</span> : projectKey && <label><input type="checkbox" checked={enabled} disabled={busy || readOnly || (!enabled && (!item.execution_available || !item.compatible))} onChange={(event) => void setEnabled(item, event.target.checked)} /> Enable for this project</label>}{!item.built_in && <button className="icon-button" title={`Remove ${item.name}`} aria-label={`Remove ${item.name}`} disabled={busy} onClick={() => void remove(item)}><Trash2 /></button>}</footer>
          </article>;
        }) : <div className="plugin-empty">No local plugin packages installed.</div>}
      </div>
      {!!project?.missing.length && <div className="plugin-missing"><strong>Required plugin versions missing</strong>{project.missing.map((item) => <span key={`${item.id}@${item.version}`}>{item.id} {item.version}</span>)}</div>}
    </section>
  </div>;
}
