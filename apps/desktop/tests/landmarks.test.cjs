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
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, filename);
  return result.exports;
}
const helpers = load("landmarks.ts");
const { moveLandmark, restoreLandmarkPairs } = helpers;
const { LandmarkHandle } = load("LandmarkHandle.tsx", {
  react: { useRef: value => ({ current: value }), useState: value => [value, () => {}] },
  "./landmarks": helpers,
});
global.Element = class {};
global.SVGElement = class extends Element {};
const { useLandmarkGestureGuard } = load("useLandmarkGestureGuard.ts", {
  react: { useRef: value => ({ current: value }), useCallback: callback => callback },
});

function handle({ mode = "html", disabled = false, point = [100, 200] } = {}) {
  const updates = [], starts = [];
  const element = mode === "svg" ? new SVGElement() : {};
  const container = { getBoundingClientRect: () => ({ width: 400, height: 200 }) };
  element.parentElement = container;
  element.ownerSVGElement = container;
  let captured = false;
  Object.assign(element, { focus() {}, setPointerCapture() { captured = true; }, hasPointerCapture() { return captured; }, releasePointerCapture() { captured = false; } });
  const rendered = LandmarkHandle({ mode, position: [20, 30], point, span: [800, -1000], number: 2,
    label: "Source landmark 2", disabled, onChange: value => updates.push(value), onStart: () => starts.push(true) });
  const event = values => ({ currentTarget: element, button: 0, pointerId: 7, clientX: 60, clientY: 50,
    stopped: false, prevented: false, stopPropagation() { this.stopped = true; }, preventDefault() { this.prevented = true; }, ...values });
  return { props: rendered.props, element, event, updates, starts };
}

test("coordinate deltas preserve the source Y convention and account for non-square maps", () => {
  assert.deepEqual(moveLandmark([100, 200], [20, 10], [800, 1000], [400, 200]), [140, 250]);
  assert.deepEqual(moveLandmark([100, 200], [20, 10], [800, -1000], [400, 200]), [140, 150]);
});
test("invalid geometry cannot introduce non-finite landmark coordinates", () => {
  const point = [100, 200];
  assert.equal(moveLandmark(point, [20, 10], [800, -1000], [0, 200]), point);
  assert.equal(moveLandmark(point, [NaN, 10], [800, -1000], [400, 200]), point);
});
test("saved pairs are restored independently without mutating scientific records", () => {
  const src = [[0, 1], [2, 3]], dst = [[10, 11], [12, 13]];
  const pairs = restoreLandmarkPairs(src, dst);
  pairs[0].source[0] = 99;
  assert.equal(src[0][0], 0);
  assert.deepEqual(pairs[1], { source: [2, 3], target: [12, 13] });
  assert.deepEqual(restoreLandmarkPairs(src, []), []);
  assert.deepEqual(restoreLandmarkPairs([[NaN, 1]], [[2, 3]]), []);
  assert.deepEqual(restoreLandmarkPairs([["0", 1]], [[2, 3]]), []);
});
for (const mode of ["html", "svg"]) {
  test(`${mode} handle preserves pointer offset, includes the final move, and blocks click-through`, () => {
    const h = handle({ mode });
    h.props.onPointerDown(h.event());
    assert.equal(h.starts.length, 1);
    h.props.onPointerMove(h.event({ clientX: 80, clientY: 60 }));
    assert.deepEqual(h.updates.at(-1), [140, 150]);
    h.props.onPointerUp(h.event({ clientX: 90, clientY: 70 }));
    assert.deepEqual(h.updates.at(-1), [160, 100]);
    assert.ok(h.element.hasPointerCapture(7), "native pointerup must release capture implicitly to preserve the click target");
    const count = h.updates.length;
    h.props.onLostPointerCapture();
    assert.equal(h.updates.length, count);
    const click = h.event();
    h.props.onClick(click);
    assert.ok(click.stopped);
  });
}
test("pointer cancellation and Escape restore the endpoint at the start of the gesture", () => {
  for (const cancel of ["pointer", "escape", "capture"]) {
    const h = handle();
    h.props.onPointerDown(h.event());
    h.props.onPointerMove(h.event({ clientX: 100 }));
    if (cancel === "pointer") h.props.onPointerCancel();
    else if (cancel === "capture") h.props.onLostPointerCapture();
    else h.props.onKeyDown(h.event({ key: "Escape" }));
    assert.deepEqual(h.updates.at(-1), [100, 200]);
  }
});
test("arrow keys offer pixel, coarse, and fine movement and invalidate the old preview", () => {
  for (const [modifiers, expected] of [[{}, 102], [{ shiftKey: true }, 120], [{ altKey: true }, 100.2]]) {
    const h = handle();
    const key = h.event({ key: "ArrowRight", ...modifiers });
    h.props.onKeyDown(key);
    assert.deepEqual(h.updates.at(-1), [expected, 200]);
    assert.equal(h.starts.length, 1);
    assert.ok(key.stopped && key.prevented);
  }
});
test("disabled handles cannot move while previewing or saving", () => {
  const h = handle({ disabled: true });
  h.props.onPointerDown(h.event());
  h.props.onPointerMove(h.event({ clientX: 100 }));
  h.props.onKeyDown(h.event({ key: "ArrowDown" }));
  assert.equal(h.starts.length, 0);
  assert.equal(h.updates.length, 0);
  assert.equal(h.props.disabled, true);
});

test("map gesture guard rejects retargeted clicks until a new background gesture starts", () => {
  const guard = useLandmarkGestureGuard();
  const marker = Object.assign(new Element(), { closest: selector => selector === "[data-landmark]" ? marker : null });
  const background = Object.assign(new Element(), { closest: () => null });
  assert.equal(guard.ignoreClick(), false);
  guard.onPointerDownCapture({ target: marker });
  assert.equal(guard.ignoreClick(), true);
  assert.equal(guard.ignoreClick(), true, "multiple compatibility clicks cannot start another pair");
  guard.onPointerDownCapture({ target: background });
  assert.equal(guard.ignoreClick(), false, "an intentional background click can still add a new pair");
  guard.onPointerDownCapture({ target: marker });
  guard.onPointerDownCapture({ target: null });
  assert.equal(guard.ignoreClick(), false);
});
