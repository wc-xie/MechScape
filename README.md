# MechScape

MechScape is a local-first scientific workspace for processing, visualizing, and analyzing spatial mechanomics experiments. The current desktop application combines a sandboxed Electron interface with the existing Python processing and registration engine.

## Features

- **Spatial exploration** with linked channels, groups, lasso/rectangle/brush selection, PCA, and niche inspection.
- **Guided processing** for optical merge, mechanomics layer construction, QC, and registration.
- **Raw curve inspection and versioned re-fitting** without overwriting prior scientific results.
- **Deterministic analyses** including group comparison, correlations, PCA, clustering, Moran/LISA, and variograms.
- **Cohorts and provenance** with sample metadata, batch summaries, immutable result records, and job history.
- **Portable snapshots** using editable `.mscape-project/` workspaces and read-only `.mscape` archives.

## macOS Desktop

```bash
./run-desktop.sh
```

Finder users can double-click `run-desktop.command`. The launcher uses the `bioafm-py310` Conda environment by default; override it with `CONDA_ENV` or `MECHSCAPE_PYTHON`.

To create an unpacked macOS application bundle:

```bash
cd mechscape-web
npm install
npm run desktop:pack
```

The application is written to `mechscape-web/dist/mac-arm64/MechScape.app`. Distribution signing and notarization require an Apple Developer ID certificate supplied through the standard electron-builder environment variables.

## Browser Development

```bash
./run-dev.sh
```

This starts the FastAPI service and Vite renderer separately. Windows equivalents are provided as `run-dev.bat`, `run-server.bat`, and `run-web.bat`.

## Documentation

Full documentation is available at [Read the Docs](https://mechscape-docs.readthedocs.io/).

## Project Layout

```
mechscape/                 # Python scientific engine and FastAPI sidecar
mechscape-web/             # React renderer and Electron shell
packaging/                 # PyInstaller sidecar entry and build script
tools/                     # JPK/BioAFM readers and processing utilities
run-desktop.sh             # macOS local desktop launcher
run-dev.sh                 # browser development launcher
```

## License

See LICENSE for details.
