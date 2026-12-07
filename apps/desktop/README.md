# MechScape Desktop

React, TypeScript, deck.gl, and Electron workspace for local mechanomics experiments. Scientific operations remain in the authenticated Python sidecar; the renderer coordinates views, selections, parameters, and persisted workspace state.

## Desktop Development

Use Python 3.10–3.12. For renderer hot reload, install the Python package and dependencies from the repository root, then run:

```bash
pip install -e '.[server,cli]'
cd apps/desktop
npm ci
npm run desktop:dev
```

Electron starts the sidecar on an available loopback port, creates a random session token, and gives the renderer only an HttpOnly cookie. Native dialogs open project YAML, Zarr stores, raw sample folders, and `.mscape` snapshots.

`MECHSCAPE_PYTHON` selects an installed Python interpreter. Windows development also discovers `.venv/Scripts/python.exe` automatically. Run `npm ci` on the target platform so Electron and native build tools match that platform.

On Windows, install with `npm ci --legacy-peer-deps`, then run `node node_modules/electron/install.js` from this directory to download the Electron runtime before starting the desktop. The [Windows build guide](../../packaging/WINDOWS_BUILD.md) includes optional mirror and proxy settings.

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

For native Windows x64 builds, follow [the PowerShell build and validation commands](../../packaging/WINDOWS_BUILD.md). They produce an NSIS installer, a ZIP, and an unpacked application under `dist/windows-<version>` in the repository root. `MECHSCAPE_SIDECAR_OUTPUT`, `MECHSCAPE_SIDECAR_DIST`, and `MECHSCAPE_PACKAGE_OUTPUT` select separate build directories when preserving another platform's products.

## Browser Surface

Run `mechscape serve` from the repository root and `npm run dev` from this directory for browser-only development. `MECHSCAPE_SERVER` overrides the Vite proxy target, which defaults to `http://127.0.0.1:8760`.
