import { useEffect, useRef, useState } from "react";
import { fitViewport, MapBounds, MapViewport, panViewport, viewportBounds, wheelZoomFactor, zoomViewport } from "./viewport";

export function useRegistrationViewport(fit: MapBounds, yDown: boolean, scope: string) {
  const ref = useRef<SVGSVGElement>(null);
  const [view, setView] = useState(fitViewport);
  const [panMode, setPanMode] = useState(false);
  const [panning, setPanning] = useState(false);
  const usedPan = useRef(false);
  const drag = useRef<{ pointer: number; x: number; y: number; width: number; height: number; view: MapViewport } | null>(null);

  useEffect(() => { setView(fitViewport()); }, [scope]);
  useEffect(() => {
    const map = ref.current;
    if (!map) return;
    // React's wheel listeners are passive; the map must consume scroll locally.
    const wheel = (event: WheelEvent) => {
      event.preventDefault(); event.stopPropagation();
      if (drag.current || map.querySelector(".landmark-handle.dragging")) return;
      const rect = map.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const anchor: [number, number] = [(event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height];
      setView(current => zoomViewport(current, anchor, wheelZoomFactor(event.deltaY, event.deltaMode, rect.height)));
    };
    map.addEventListener("wheel", wheel, { passive: false });
    return () => map.removeEventListener("wheel", wheel);
  }, []);

  const finishPan = (event: React.PointerEvent<SVGSVGElement>) => {
    if (event.pointerId !== drag.current?.pointer) return;
    event.stopPropagation();
    drag.current = null;
    setPanning(false);
  };
  return {
    ref, zoom: view.zoom, bounds: viewportBounds(fit, view, yDown), panMode, setPanMode, panning,
    reset: () => setView(fitViewport()),
    zoomBy: (factor: number) => setView(current => zoomViewport(current, [0.5, 0.5], factor)),
    ignoreClick: () => panMode || usedPan.current,
    onPointerDownCapture: (event: React.PointerEvent<SVGSVGElement>) => {
      usedPan.current = panMode || event.button === 1;
      if (!usedPan.current || (event.button !== 0 && event.button !== 1)) return;
      event.preventDefault(); event.stopPropagation();
      const rect = event.currentTarget.getBoundingClientRect();
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, width: rect.width, height: rect.height, view };
      setPanning(true);
    },
    onPointerMoveCapture: (event: React.PointerEvent<SVGSVGElement>) => {
      const current = drag.current;
      if (!current || event.pointerId !== current.pointer) return;
      event.stopPropagation();
      setView(panViewport(current.view, [event.clientX - current.x, event.clientY - current.y], [current.width, current.height]));
    },
    onPointerUpCapture: finishPan,
    onPointerCancelCapture: finishPan,
    onLostPointerCapture: finishPan,
  };
}
