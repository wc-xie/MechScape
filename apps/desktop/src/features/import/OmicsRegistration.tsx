import { useEffect, useState } from "react";
import { ArrowRight, LocateFixed } from "lucide-react";
import { api, MicroscopyLayer, ModalityLayer, ProjectSummary, SitesCollection } from "../../api/client";
import { SpatialTranscriptomicsRegistrationDialog } from "../plugins/SpatialTranscriptomicsRegistrationDialog";
import { MicroscopyRegistrationDialog } from "../microscopy/MicroscopyRegistrationDialog";
import { isSpatialPointLayer, spatialModalityLabel, spatialSourceUnit } from "../plugins/spatialPointLayers";

export function OmicsRegistration({project, onTissue, onContinue}: {project: ProjectSummary; onTissue: () => void; onContinue: () => void}) {
  const [layers, setLayers] = useState<ModalityLayer[]>([]);
  const [images, setImages] = useState<MicroscopyLayer[]>([]);
  const [sites, setSites] = useState<SitesCollection | null>(null);
  const [spatial, setSpatial] = useState<ModalityLayer | null>(null);
  const [image, setImage] = useState<MicroscopyLayer | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const refresh = async () => {
    setLoading(true); setError('');
    try { const [workspace, microscopy, points] = await Promise.all([api.workspace(project.key), api.microscopy(project.key), api.sites(project.key)]); setLayers(workspace.modality_layers ?? []); setImages(microscopy.layers); setSites(points); }
    catch (cause) { setError(String(cause)); }
    finally { setLoading(false); }
  };
  useEffect(() => { void refresh(); }, [project.key]);
  return <div className="import-card omics-registration-review">
    <div className="import-heading"><span className="eyebrow">Multimodal registration</span><h1>Register sample layers</h1></div>
    <div className="omics-source-row"><LocateFixed /><span><strong>Mechanomics tissue image</strong><small>{project.registered ? 'Registration saved' : 'Stage coordinates; registration pending'}</small></span><button className="button secondary compact" onClick={onTissue}>Align tissue</button></div>
    {loading && <p role="status">Loading sample layers...</p>}
    {layers.filter(isSpatialPointLayer).map(layer => <div className="omics-source-row" key={layer.id}><LocateFixed /><span><strong>{layer.name}</strong><small>{spatialModalityLabel(layer)} · {layer.active_transform_id ? 'Registration saved' : `${spatialSourceUnit(layer)}; not aligned`}</small></span><button className="button secondary compact" disabled={!project.n_sites} onClick={() => setSpatial(layer)}>Register spots</button></div>)}
    {images.map(layer => <div className="omics-source-row" key={layer.id}><LocateFixed /><span><strong>{layer.name}</strong><small>{layer.registered ? 'Registration saved' : 'Source image; not aligned'}</small></span><button className="button secondary compact" disabled={!sites?.features.length} onClick={() => setImage(layer)}>Register image</button></div>)}
    {error && <p className="panel-error" role="alert">{error}</p>}
    <footer className="import-footer"><span>Unregistered layers remain in their source coordinates.</span><button className="button primary" onClick={onContinue}>Continue<ArrowRight /></button></footer>
    {spatial && <SpatialTranscriptomicsRegistrationDialog projectKey={project.key} layer={spatial} imageCoordinateSystem={project.registered ? 'registered' : 'stage_um'} onClose={() => setSpatial(null)} onDone={async () => {await refresh();}} />}
    {image && <MicroscopyRegistrationDialog projectKey={project.key} layer={image} sites={sites} onClose={() => setImage(null)} onDone={() => void refresh()} />}
  </div>;
}
