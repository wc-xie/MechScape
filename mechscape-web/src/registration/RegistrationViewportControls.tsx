import { Hand, Maximize, ZoomIn, ZoomOut } from "lucide-react";

export function RegistrationViewportControls({ name, viewport }: {
  name: string;
  viewport: { zoom: number; panMode: boolean; setPanMode: (value: boolean) => void; zoomBy: (factor: number) => void; reset: () => void };
}) {
  return <div className="registration-viewport-tools" role="toolbar" aria-label={`${name} map navigation`}>
    <button type="button" className="icon-button" title="Pan map" aria-label={`Pan ${name} map`} aria-pressed={viewport.panMode} onClick={() => viewport.setPanMode(!viewport.panMode)}><Hand /></button>
    <button type="button" className="icon-button" title="Zoom out" aria-label={`Zoom out ${name} map`} disabled={viewport.zoom <= 0.5} onClick={() => viewport.zoomBy(1 / 1.5)}><ZoomOut /></button>
    <output aria-label={`${name} map zoom`}>{Math.round(viewport.zoom * 100)}%</output>
    <button type="button" className="icon-button" title="Zoom in" aria-label={`Zoom in ${name} map`} disabled={viewport.zoom >= 32} onClick={() => viewport.zoomBy(1.5)}><ZoomIn /></button>
    <button type="button" className="icon-button" title="Fit to view" aria-label={`Fit ${name} map`} onClick={viewport.reset}><Maximize /></button>
  </div>;
}
