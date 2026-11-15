import { useCallback, useRef } from "react";

export function useLandmarkGestureGuard() {
  const editingLandmark = useRef(false);
  const onPointerDownCapture = useCallback((event: React.PointerEvent<Element>) => {
    editingLandmark.current = event.target instanceof Element && event.target.closest("[data-landmark]") !== null;
  }, []);
  // Some native pointer sequences retarget the final click to the map.
  // Reset on the next pointerdown, not on pointerup or the first click.
  const ignoreClick = useCallback(() => editingLandmark.current, []);
  return { onPointerDownCapture, ignoreClick };
}
