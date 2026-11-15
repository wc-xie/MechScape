const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");

const filename = path.resolve(__dirname, "../src/features/plugins/spatialPointLayers.ts");
const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022},
}).outputText;
const helpers = new Module(filename, module);
helpers._compile(compiled, filename);
const {isSpatialPointLayer, spatialModalityLabel, spatialSourceUnit} = helpers.exports;

test("ST and MSI share point registration without treating microscopy as spots", () => {
  assert.ok(isSpatialPointLayer({modality: "spatial_transcriptomics"}));
  assert.ok(isSpatialPointLayer({modality: "spatial_metabolomics"}));
  assert.equal(isSpatialPointLayer({modality: "multiplex_if"}), false);
});

test("MSI keeps its own modality label and declared or unknown units", () => {
  assert.equal(spatialModalityLabel({modality: "spatial_metabolomics"}), "Spatial metabolomics");
  assert.equal(spatialSourceUnit({unit: "um"}), "\u00b5m");
  assert.equal(spatialSourceUnit({unit: "source units"}), "source units");
  assert.equal(spatialSourceUnit({unit: "source pixels"}), "px");
});
