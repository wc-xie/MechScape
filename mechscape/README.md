# mechscape

Mechanomics (AFM) spatial pre-processing for MechScape — one pipeline:

See [AFM coordinate registration](docs/coordinate-frames.md) for the shared
sample-surface convention used by optical mosaics and force-map centres.

```
tilt merge  ->  layer generator  ->  coordinate registration
```

Every stage is a pure, versioned op over a single `SpatialData` (OME-NGFF / zarr)
store per sample. The same ops back the CLI and the local web app; no science
lives in a GUI. Implements `architecture_redesign/ARCHITECTURE.md`, scoped to the
Mechanomics modality.

## Install (development)

```bash
conda activate bioafm-py310
pip install -e mechscape[server,dev]
```

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | store + IO + `migrate` | ✅ |
| 2 | stage 1 — `tilt_merge` op + CLI | ✅ |
| 3 | stage 2 — `build_layer` op | ✅ |
| 4 | stage 3 — `align` ops (landmark / TPS / contour-ICP) | ✅ |
| 5 | workflow + `project.yaml` + `run` + legacy-yaml export | ✅ |
| 6 | `mechscape-server` (FastAPI) | ✅ |
| 7 | `mechscape-web` (React + deck.gl SPA) | ✅ |
| 8 | packaging + docs + `.gitignore` | ✅ |

Full walkthrough: [`docs/tutorial.md`](docs/tutorial.md). 44 tests (`pytest mechscape/tests`).

## Local web app

Windows: double-click **`run-dev.bat`** (repo root) — starts the service + web app
in two consoles, opens the browser, pre-fills the dev token. Or manually:

```bash
mechscape serve --port 8760           # FastAPI service; prints a bearer token
cd mechscape-web && npm install && npm run dev   # http://localhost:5173
```

The browser does no science — it renders `mechscape-server` output and gathers
parameters for the same ops the CLI runs. **Browse…** picks a `project.yaml`, a
`.mscape.zarr`, or a raw sample folder (server-side `GET /fs`); landmark picking
on the deck.gl canvas produces exactly the arrays `mechscape register` consumes.

## Run the pipeline

```bash
mechscape new  <tiling_folder> <base_dir> --out project.yaml --sample <id>
mechscape run  project.yaml            # tilt_merge -> build_layer -> register
mechscape info <id>.mscape.zarr
mechscape export <id>.mscape.zarr      # legacy OmicsLayer.yaml view
```

Each stage is content-hash cached; a re-run skips unchanged stages. QC reports
land in `<id>.mscape.qc/`.

## Store layout

```
<sample>.mscape.zarr
  images/tissue        merged optical image, multiscale, lazy   (coord: stage_um[, registered])
  tables/mech          AnnData  sites x mechanical channels      (obsm['spatial'] in stage µm)
  shapes/mech_sites    niche footprints
  attrs.mechscape      schema version, sample id, provenance
```

## Migrate an existing sample

```bash
mechscape migrate omics_data/data/mechanomics/core/HSX/Microrheology-c-d14-kj-2/Microrheology-c-d14-kj-2_OmicsLayer.yaml
mechscape info    omics_data/data/mechanomics/core/HSX/Microrheology-c-d14-kj-2/Microrheology-c-d14-kj-2.mscape.zarr
```

The local web file browser detects the RO-Crate dataset and opens it as
**MechScape data**. If the data package is stored elsewhere, set
`MECHSCAPE_DATA_ROOT` to its root (the directory containing
`ro-crate-metadata.json`).
