const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");

function load(name, overrides = {}) {
  const filename = path.resolve(__dirname, "../src/features/registration", name);
  const result = new Module(filename, module);
  result.paths = module.paths;
  result.require = name => overrides[name] ?? require(name);
  result._compile(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, filename);
  return result.exports;
}
const helpers = load("viewport.ts");
const { fitViewport, zoomViewport, panViewport, viewportBounds, wheelZoomFactor } = helpers;
const { moveLandmark } = load("landmarks.ts");
const close = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-8, `${actual} != ${expected}`);
const worldAt = (fit, view, anchor, yDown) => {
  const bounds = viewportBounds(fit, view, yDown);
  return [bounds.midX + (anchor[0] - 0.5) * bounds.span, bounds.midY + (anchor[1] - 0.5) * bounds.span * (yDown ? 1 : -1)];
};

test("wheel zoom keeps the world coordinate under the cursor for ST, MSI, and target Y conventions", () => {
  const fit = { midX: 150, midY: -400, span: 2500 };
  for (const yDown of [true, false]) {
    let view = panViewport(fitViewport(), [40, -20], [400, 300]);
    for (const anchor of [[0.1, 0.8], [0.7, 0.2], [0.5, 0.5]]) {
      const before = worldAt(fit, view, anchor, yDown);
      view = zoomViewport(view, anchor, 2.2);
      const after = worldAt(fit, view, anchor, yDown);
      after.forEach((value, index) => close(value, before[index]));
    }
  }
});

test("zoom is reversible, bounded, and rejects non-finite input", () => {
  const initial = fitViewport();
  const restored = zoomViewport(zoomViewport(initial, [0.3, 0.9], 2), [0.3, 0.9], 0.5);
  assert.equal(restored.zoom, 1);
  restored.offset.forEach(value => close(value, 0));
  assert.equal(zoomViewport(initial, [0, 0], 1e9).zoom, 32);
  assert.equal(zoomViewport(initial, [0, 0], 1e-9).zoom, 0.5);
  for (const factor of [0, -1, Infinity, NaN]) assert.equal(zoomViewport(initial, [0, 0], factor), initial);
  assert.equal(zoomViewport(initial, [NaN, 0], 2), initial);
});

test("wheel input handles pixels, lines, pages, zero, and excessive trackpad deltas", () => {
  close(wheelZoomFactor(2, 1, 300), wheelZoomFactor(32, 0, 300));
  close(wheelZoomFactor(1, 2, 300), wheelZoomFactor(300, 0, 300));
  close(wheelZoomFactor(-100, 0, 300) * wheelZoomFactor(100, 0, 300), 1);
  assert.equal(wheelZoomFactor(0, 0, 300), 1);
  assert.equal(wheelZoomFactor(NaN, 0, 300), 1);
  assert.equal(wheelZoomFactor(1e9, 0, 300), wheelZoomFactor(600, 0, 300));
});

test("pan and landmark deltas remain screen-accurate on zoomed non-square maps", () => {
  const fit = { midX: 100, midY: 200, span: 800 };
  const view = zoomViewport(fitViewport(), [0.5, 0.5], 4);
  const panned = panViewport(view, [40, 20], [400, 200]);
  const bounds = viewportBounds(fit, panned, false);
  close(bounds.midX, 80); close(bounds.midY, 220); close(bounds.span, 200);
  assert.deepEqual(moveLandmark([100, 200], [40, 20], [bounds.span, -bounds.span], [400, 200]), [120, 180]);
  assert.equal(panViewport(view, [40, 20], [0, 200]), view);
  assert.equal(panViewport(view, [NaN, 20], [400, 200]), view);
});

test("view navigation never mutates fit bounds or shared coordinates and fit resets only the camera", () => {
  const fit = Object.freeze({ midX: 100, midY: 200, span: 800 });
  const initial = fitViewport();
  const zoomed = zoomViewport(initial, [0.1, 0.8], 3);
  viewportBounds(fit, zoomed, true);
  assert.deepEqual(initial, { zoom: 1, offset: [0, 0] });
  assert.deepEqual(viewportBounds(fit, fitViewport(), true), fit);
  assert.deepEqual(viewportBounds(fit, fitViewport(), false), fit);
});

function mountedViewport() {
  const states = [], effects = [];
  let slot = 0;
  const { useRegistrationViewport } = load("useRegistrationViewport.ts", {
    "./viewport": helpers,
    react: {
      useRef: current => ({ current }),
      useState: value => {
        const index = slot++;
        states[index] = typeof value === "function" ? value() : value;
        return [states[index], value => { states[index] = typeof value === "function" ? value(states[index]) : value; }];
      },
      useEffect: callback => effects.push(callback),
    },
  });
  let listener, activeDrag = false, removed;
  const map = {
    getBoundingClientRect: () => ({ left: 10, top: 20, width: 400, height: 200 }),
    querySelector: () => activeDrag ? {} : null,
    addEventListener(name, callback, options) { assert.equal(name, "wheel"); assert.equal(options.passive, false); listener = callback; },
    removeEventListener(name, callback) { assert.equal(name, "wheel"); assert.equal(callback, listener); removed = true; },
    setPointerCapture() {},
  };
  const hook = useRegistrationViewport({ midX: 0, midY: 0, span: 100 }, true, "sample");
  hook.ref.current = map;
  const cleanups = effects.map(callback => callback());
  const event = values => ({ currentTarget: map, button: 1, pointerId: 1, clientX: 110, clientY: 120,
    deltaY: -100, deltaMode: 0, stopped: false, prevented: false,
    stopPropagation() { this.stopped = true; }, preventDefault() { this.prevented = true; }, ...values });
  return { hook, states, event, wheel: value => listener(value), setDragging: value => { activeDrag = value; },
    cleanup: () => { cleanups.forEach(callback => callback?.()); assert.ok(removed); } };
}

test("native wheel listener consumes scrolling locally, preserves cursor anchor, and cleans up", () => {
  const h = mountedViewport();
  const event = h.event(); h.wheel(event);
  assert.ok(event.prevented && event.stopped);
  assert.ok(h.states[0].zoom > 1);
  const position = worldAt({ midX: 0, midY: 0, span: 100 }, h.states[0], [0.25, 0.5], true);
  close(position[0], -25); close(position[1], 0);
  h.cleanup();
});

test("wheel cannot change the camera during landmark or pan dragging", () => {
  const h = mountedViewport();
  h.setDragging(true); h.wheel(h.event());
  assert.equal(h.states[0].zoom, 1);
  h.setDragging(false); h.hook.onPointerDownCapture(h.event()); h.wheel(h.event());
  assert.equal(h.states[0].zoom, 1);
  h.cleanup();
});

test("middle-button pan consumes the gesture and suppresses click-through until the next click", () => {
  const h = mountedViewport();
  const down = h.event(); h.hook.onPointerDownCapture(down);
  assert.ok(down.prevented && down.stopped);
  h.hook.onPointerMoveCapture(h.event({ clientX: 150, clientY: 140 }));
  assert.deepEqual(h.states[0].offset, [-0.1, -0.1]);
  h.hook.onPointerUpCapture(h.event());
  assert.ok(h.hook.ignoreClick());
  h.hook.onPointerDownCapture(h.event({ button: 0 }));
  assert.equal(h.hook.ignoreClick(), false);
  h.cleanup();
});
