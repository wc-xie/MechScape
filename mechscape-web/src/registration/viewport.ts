export type ViewPoint = [number, number];
export interface MapBounds { midX: number; midY: number; span: number }
export interface MapViewport { zoom: number; offset: ViewPoint }

export const fitViewport = (): MapViewport => ({ zoom: 1, offset: [0, 0] });
const validPoint = (point: ViewPoint) => point.every(Number.isFinite);

export function zoomViewport(view: MapViewport, anchor: ViewPoint, factor: number): MapViewport {
  if (!validPoint(anchor) || !Number.isFinite(factor) || factor <= 0) return view;
  const zoom = Math.max(0.5, Math.min(32, view.zoom * factor));
  if (zoom === view.zoom) return view;
  const shift = 1 / view.zoom - 1 / zoom;
  return { zoom, offset: [view.offset[0] + (anchor[0] - 0.5) * shift, view.offset[1] + (anchor[1] - 0.5) * shift] };
}

export function panViewport(view: MapViewport, delta: ViewPoint, size: ViewPoint): MapViewport {
  if (!validPoint(delta) || !validPoint(size) || size.some(value => value <= 0)) return view;
  return { ...view, offset: [view.offset[0] - delta[0] / size[0] / view.zoom, view.offset[1] - delta[1] / size[1] / view.zoom] };
}

export function viewportBounds(fit: MapBounds, view: MapViewport, yDown: boolean): MapBounds {
  return { midX: fit.midX + view.offset[0] * fit.span, midY: fit.midY + view.offset[1] * fit.span * (yDown ? 1 : -1), span: fit.span / view.zoom };
}

export function wheelZoomFactor(deltaY: number, deltaMode: number, height: number): number {
  const pixels = deltaY * (deltaMode === 1 ? 16 : deltaMode === 2 ? height : 1);
  if (!Number.isFinite(pixels)) return 1;
  return Math.exp(-Math.max(-600, Math.min(600, pixels)) * 0.002);
}
