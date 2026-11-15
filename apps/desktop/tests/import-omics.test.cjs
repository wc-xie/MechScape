const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

const filename = path.resolve(__dirname, "../src/features/import/OmicsSelection.tsx");
const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022},
}).outputText;
const component = new Module(filename, module);
component.paths = Module._nodeModulePaths(path.dirname(filename));
component._compile(compiled, filename);
const { OmicsSelection } = component.exports;
const modalities = [
  {id: "st", name: "ST", modality: "spatial_transcriptomics", label: "Spatial transcriptomics", supported: true, path: "/sample/st", relationship: "unknown", summary: "8 positioned spots", reason: ""},
  {id: "if", name: "IF.ome.tif", modality: "multiplex_if", label: "Multiplex IF", supported: true, path: "/sample/if", relationship: "unknown", summary: "2 channels", reason: ""},
  {id: "msi", name: "MSI", modality: "spatial_metabolomics", label: "Spatial metabolomics", supported: false, path: "/sample/msi", relationship: "unknown", summary: "", reason: "No compatible importer"},
];
const discovery = {sample_folder: "/sample", sample_name: "Sample", primary_source: "/sample/afm", mechanomics_sources: [{name: "AFM", path: "/sample/afm"}], modalities, existing_project: null};
function render(overrides = {}) {
  return renderToStaticMarkup(React.createElement(OmicsSelection, {
    discovery, settings: {source_folder: "/sample/afm", selected_modality_ids: ["st", "if"]}, busy: false, error: "", onSettings() {}, onBack() {}, onContinue() {}, ...overrides,
  }));
}

test("omics selection lists supported and unsupported sources with explicit choices", () => {
  const html = render();
  assert.match(html, /Review AFM \+ 2 omics/);
  assert.match(html, /Import ST/);
  assert.match(html, /Import IF\.ome\.tif/);
  assert.match(html, /aria-label="Import MSI"[^>]*disabled=""/);
  assert.match(html, /Section relationship unconfirmed/);
  assert.match(html, /No compatible importer/);
});

test("existing sample imports additional omics without replacing AFM", () => {
  const html = render({discovery: {...discovery, existing_project: "/sample/data.mscape.zarr"}});
  assert.match(html, /AFM data and saved results will be retained/);
  assert.match(html, /Import 2 selected omics/);
  assert.doesNotMatch(html, /name="primary-afm"/);
  assert.doesNotMatch(html, /Registration pending/);
  assert.match(html, /Registration review/);
  assert.match(render({discovery: {...discovery, existing_project: "/sample/data.mscape.zarr"}, settings: {source_folder: "/sample/afm", selected_modality_ids: []}}), /Review registration/);
});

test("import startup locks individual, bulk, and primary-source choices", () => {
  const html = render({busy: true});
  const inputs = html.match(/<input\b[^>]*>/g);
  assert.equal(inputs.length, 5);
  assert.ok(inputs.every(input => input.includes('disabled=""')));
});
