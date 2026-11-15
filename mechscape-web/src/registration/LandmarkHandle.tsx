import { useRef, useState } from "react";
import { LandmarkPoint, moveLandmark } from "./landmarks";

export function LandmarkHandle({ mode = "svg", position, positionUnit = "%", point, span, number, label, disabled = false, onChange, onStart }: {
  mode?: "svg" | "html";
  position: LandmarkPoint;
  positionUnit?: "%" | "px";
  point: LandmarkPoint;
  span: LandmarkPoint;
  number: number;
  label: string;
  disabled?: boolean;
  onChange: (point: LandmarkPoint) => void;
  onStart?: () => void;
}) {
  const drag = useRef<{ pointer: number; start: LandmarkPoint; point: LandmarkPoint; size: LandmarkPoint; span: LandmarkPoint } | null>(null);
  const [dragging, setDragging] = useState(false);
  type Element = SVGGElement | HTMLButtonElement;
  const sizeFor = (element: Element): LandmarkPoint => {
    const parent = element instanceof SVGElement ? element.ownerSVGElement : element.parentElement;
    const rect = parent?.getBoundingClientRect();
    return [rect?.width ?? 0, rect?.height ?? 0];
  };
  const cancel = () => {
    const current = drag.current;
    drag.current = null;
    setDragging(false);
    if (current) onChange(current.point);
  };
  const move = (event: React.PointerEvent<Element>) => {
    const current = drag.current;
    if (!current || event.pointerId !== current.pointer) return;
    event.stopPropagation();
    onChange(moveLandmark(current.point, [event.clientX - current.start[0], event.clientY - current.start[1]], current.span, current.size));
  };
  const handlers = {
    onClick: (event: React.MouseEvent<Element>) => event.stopPropagation(),
    onPointerDown: (event: React.PointerEvent<Element>) => {
      event.stopPropagation();
      if (disabled || event.button !== 0) return;
      event.preventDefault();
      event.currentTarget.focus({ preventScroll: true });
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { pointer: event.pointerId, start: [event.clientX, event.clientY], point: [...point], span: [...span], size: sizeFor(event.currentTarget) };
      setDragging(true);
      onStart?.();
    },
    onPointerMove: move,
    onPointerUp: (event: React.PointerEvent<Element>) => {
      if (!drag.current || event.pointerId !== drag.current.pointer) return;
      move(event);
      drag.current = null;
      setDragging(false);
      // Let the browser release capture implicitly after pointerup.
    },
    onPointerCancel: cancel,
    onLostPointerCapture: cancel,
    onKeyDown: (event: React.KeyboardEvent<Element>) => {
      if (event.key === "Escape" && drag.current) {
        event.stopPropagation(); event.preventDefault(); cancel(); return;
      }
      const direction: LandmarkPoint | null = event.key === "ArrowLeft" ? [-1, 0] : event.key === "ArrowRight" ? [1, 0]
        : event.key === "ArrowUp" ? [0, -1] : event.key === "ArrowDown" ? [0, 1] : null;
      if (!direction || disabled) return;
      event.stopPropagation(); event.preventDefault();
      const step = event.shiftKey ? 10 : event.altKey ? 0.1 : 1;
      onStart?.();
      onChange(moveLandmark(point, [direction[0] * step, direction[1] * step], span, sizeFor(event.currentTarget)));
    },
  };
  const attributes = {
    "aria-label": label,
    "aria-disabled": disabled,
    "data-landmark": number,
    "data-point-x": point[0],
    "data-point-y": point[1],
    className: `landmark-handle ${mode === "html" ? "landmark-handle-html" : "landmark-handle-svg"}${dragging ? " dragging" : ""}`,
  };
  return mode === "html" ? <button type="button" {...attributes} {...handlers} disabled={disabled} title={label}
    style={{ left: `${position[0]}${positionUnit}`, top: `${position[1]}${positionUnit}` }}>{number}</button>
    : <g {...attributes} {...handlers} role="button" tabIndex={disabled ? -1 : 0} transform={`translate(${position[0]} ${position[1]})`}>
      <title>{label}</title><circle className="landmark-hit" r="3" /><circle className="landmark-dot" r="1.2" /><text x="1.7" y="-1.5">{number}</text>
    </g>;
}
