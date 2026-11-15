import { ArrowLeft, ArrowRight, Database, Layers3 } from "lucide-react";
import { ImportSettings, SampleImportDiscovery } from "../../api/client";

export function OmicsSelection({discovery, settings, busy, error, onSettings, onBack, onContinue}: {
  discovery: SampleImportDiscovery; settings: ImportSettings; busy: boolean; error: string;
  onSettings: (settings: ImportSettings) => void; onBack: () => void; onContinue: () => void;
}) {
  const eligible = discovery.modalities.filter(item => item.supported);
  const selected = settings.selected_modality_ids ?? [];
  const classes = [...new Set(discovery.modalities.map(item => item.modality))];
  return <div className="import-card omics-selection">
    <div className="import-heading"><span className="eyebrow">Sample import</span><h1>{discovery.sample_name}</h1></div>
    <div className="omics-import-path" title={discovery.sample_folder}>{discovery.sample_folder}</div>
    <section className="import-section"><h2><Database /> Mechanomics</h2>
      {discovery.existing_project ? <p role="status">Existing project; AFM data and saved results will be retained.</p> : discovery.mechanomics_sources.map(source =>
        <label className="omics-source-row" key={source.path}><input type="radio" name="primary-afm" disabled={busy} checked={settings.source_folder === source.path} onChange={() => onSettings({...settings, source_folder: source.path, base_dir: source.path, sample_manifest: '', acquisition_id: ''})} /><span><strong>{source.name}</strong><small>{source.path}</small></span></label>)}
    </section>
    <div className="section-title"><h2><Layers3 /> Additional omics</h2>{eligible.length > 0 && <label className="omics-select-all"><input type="checkbox" disabled={busy} checked={eligible.every(item => selected.includes(item.id))} onChange={event => onSettings({...settings, selected_modality_ids: event.target.checked ? eligible.map(item => item.id) : []})} /> Select all supported</label>}</div>
    {!classes.length && <p>No additional omics sources detected.</p>}
    {classes.map(kind => <section className="import-section" key={kind} aria-label={discovery.modalities.find(item => item.modality === kind)?.label}><h3>{discovery.modalities.find(item => item.modality === kind)?.label}</h3>
      {discovery.modalities.filter(item => item.modality === kind).map(item => <label className={`omics-source-row ${!item.supported ? 'unavailable' : ''}`} key={item.id}>
        <input type="checkbox" aria-label={`Import ${item.name}`} checked={selected.includes(item.id)} disabled={!item.supported || busy} onChange={event => onSettings({...settings, selected_modality_ids: event.target.checked ? [...selected, item.id] : selected.filter(id => id !== item.id)})} />
        <span><strong>{item.name}</strong><small title={item.path}>{item.path}</small><small>{item.supported ? item.summary : item.reason}</small>{item.supported && <small>{item.relationship === 'unknown' ? 'Section relationship unconfirmed' : item.relationship.replaceAll('_', ' ')} · Registration review</small>}</span>
      </label>)}
    </section>)}
    {error && <p className="panel-error" role="alert">{error}</p>}
    <footer className="import-footer"><button className="button quiet" disabled={busy} onClick={onBack}><ArrowLeft />Back</button><button className="button primary" disabled={busy || !settings.source_folder} onClick={onContinue}><ArrowRight />{discovery.existing_project ? selected.length ? `Import ${selected.length} selected omics` : 'Review registration' : `Review AFM${selected.length ? ` + ${selected.length} omics` : ''}`}</button></footer>
  </div>;
}
