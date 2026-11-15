const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");
const filename = path.resolve(__dirname, "../src/features/annotations/geometry.ts");
const mod = new Module(filename, module);
mod._compile(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, filename);
const { rectangle, contains, moveVertex, rgb } = mod.exports;
test("rectangle drawing works in either drag direction and includes its boundary", () => {
  for (const [a, b] of [[[0, 0], [10, 20]], [[10, 20], [0, 0]]]) {
    const points = rectangle(a, b);
    assert.ok(contains(points, [5, 10]));
    assert.ok(contains(points, [0, 10]));
    assert.ok(contains(points, [10, 20]));
    assert.equal(contains(points, [-1, 10]), false);
    assert.equal(contains(points, [5, 21]), false);
  }
});
test("concave ROIs and negative source coordinates remain distinct", () => {
  const points = [[-10, -10], [0, -10], [0, -5], [-5, -5], [-5, 0], [-10, 0]];
  assert.ok(contains(points, [-8, -2]));
  assert.equal(contains(points, [-2, -2]), false);
  assert.equal(contains(points, [8, 2]), false);
  assert.equal(contains([[1, 1]], [1, 1]), false);
});
test("vertex edits and whole-ROI moves do not mutate saved geometry", () => {
  const points = rectangle([0, 0], [10, 10]);
  assert.deepEqual(moveVertex(points, 1, [10, 0], [12, 3])[1], [12, 3]);
  assert.deepEqual(moveVertex(points, 1, [11, 1], [13, 4])[1], [12, 3], "off-center grabs must not snap vertices to the pointer");
  assert.deepEqual(moveVertex(points, -1, [5, 5], [8, 1]), [[3, -4], [13, -4], [13, 6], [3, 6]]);
  assert.deepEqual(points, rectangle([0, 0], [10, 10]));
  assert.deepEqual(rgb("#d98b39"), [217, 139, 57]);
});
