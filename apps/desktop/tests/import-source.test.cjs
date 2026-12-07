const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");

const filename = path.resolve(__dirname, "../src/features/import/sourceSettings.ts");
const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const settingsModule = new Module(filename, module);
settingsModule.paths = Module._nodeModulePaths(path.dirname(filename));
settingsModule._compile(compiled, filename);
const { withRawSource } = settingsModule.exports;

test("switching raw folders clears sample binding and detected scientific inputs", () => {
  const before = {source_folder: "/sample-a", sample_id: "A", sample_manifest: "/catalog/a.yaml", acquisition_id: "a",
    tiling_folder: "/sample-a/tiles", base_dir: "/sample-a/afm", qi_folder: "/sample-a/qi",
    selected_collection_ids: ["a"], collection_overrides: {a: {label: "A"}},
    preprocessing_recipe: {nodes: []}, preview_recipe_hash: "stale-preview", processing_mode: "jpk_tsv", processed_dir: "/sample-a/exports", sample_folder: "/sample-a", selected_modality_ids: ["st-a"], output_resolution: "quarter", raw_retention: "managed"};
  const next = withRawSource(before, "/sample-b");
  for (const field of ["sample_id", "sample_manifest", "acquisition_id", "tiling_folder", "base_dir", "qi_folder", "preview_recipe_hash"]) assert.equal(next[field], "");
  assert.deepEqual(next.selected_collection_ids, []);
  assert.deepEqual(next.collection_overrides, {});
  assert.equal(next.preprocessing_recipe, null);
  assert.equal(next.processing_mode, "workflow");
  assert.equal(next.processed_dir, "");
  assert.equal(next.sample_folder, "");
  assert.deepEqual(next.selected_modality_ids, []);
  assert.equal(next.output_resolution, "quarter");
  assert.equal(next.raw_retention, "managed");
  assert.equal(before.source_folder, "/sample-a");
  assert.equal(withRawSource(before, "/sample-a"), before);
});
