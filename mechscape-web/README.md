# MechScape Desktop

React, TypeScript, deck.gl, and Electron workspace for local mechanomics experiments. Scientific operations remain in the authenticated Python sidecar; the renderer coordinates views, selections, parameters, and persisted workspace state.

## Desktop Development

From the repository root on macOS:

```bash
./run-desktop.sh
```

For renderer hot reload, install the Python package and dependencies first, then run:

```bash
conda activate bioafm-py310
pip install -e './mechscape[server]'
cd mechscape-web
npm install
npm run desktop:dev
```

Electron starts the sidecar on an available loopback port, creates a random session token, and gives the renderer only an HttpOnly cookie. Native dialogs open project YAML, Zarr stores, raw sample folders, and `.mscape` snapshots.

## Workspace

- `Explore`: tissue and niche map, linked selection, groups, inspector, curves, and results.
- `Process`: import and pipeline stages with configuration, QC, cancellation, retry, and progress.
- `Analyze`: group comparison, correlation, PCA, clustering, Moran/LISA, and variograms.
- `Cohort`: compatible project manifests, sample metadata, faceted summaries, and batch checks.
- `History`: immutable fit, analysis, transform, and job provenance.

## Packaging

```bash
npm run build             # renderer only
npm run sidecar:build     # platform-local PyInstaller service
npm run desktop:pack      # unpacked application for the current platform
npm run desktop:dist      # DMG/ZIP on macOS; NSIS/ZIP on Windows
```

The macOS build targets Apple Silicon. `MECHSCAPE_PYTHON` can select a packaging environment containing FastAPI, PyInstaller, SpatialData, and Zarr 2.
Electron Builder runs from a system-volume staging directory so macOS AppleDouble metadata on external project volumes cannot corrupt ASAR integrity generation. Set `MECHSCAPE_ELECTRON_DIST` to a local Electron archive or extracted distribution when an offline build is required.

## Browser Surface

The existing browser client remains available through `../run-dev.sh`. `MECHSCAPE_SERVER` overrides the Vite proxy target, which defaults to `http://127.0.0.1:8760`.
