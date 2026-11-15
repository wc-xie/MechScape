# Tutorial — pre-processing one Mechanomics sample

This walks a raw BioAFM sample through the whole pipeline into a single
`SpatialData` store, then registers it — headless, then interactively.

## 0. Environment

```bash
conda activate bioafm-py310
pip install -e mechscape[server,dev]
```

## 1. What a raw sample looks like

```
Microrheology-c-d14-kj-2/
├── tiling-21.56.03.022/                  # optical calibration tiles
│   ├── optical-calibration-*.jpk-opt-cal
│   └── snapshot-*.jpg
├── map-data-*.jpk-force-map              # one force map per measurement site (niche)
└── c-d14-kj-2_processed-*/               # afm_microrheology output, one *.tsv per niche
```

## 2. Make a project and run it

```bash
mechscape new  Microrheology-c-d14-kj-2/tiling-21.56.03.022  Microrheology-c-d14-kj-2 \
               --sample c-d14-kj-2 --out project.yaml

mechscape run  project.yaml
```

`run` executes three pure ops over one store, each content-hash cached:

| stage | reads | writes |
|---|---|---|
| `tilt_merge` | the `tiling-*` folder (via `tools/bioafm_image_merger`) | `images/tissue` — multiscale OME-Zarr in the `stage_um` frame |
| `build_layer` | JPK metadata + the `*_processed/*.tsv` files | `tables/mech` — AnnData, `obsm['spatial']` in µm, validated channels, freq sweeps in `obsm` |
| `register` | landmarks (none yet → `not_configured`) | the `registered` coordinate system |

QC reports (HTML + figures) land in `c-d14-kj-2.mscape.qc/`.

```bash
mechscape info c-d14-kj-2.mscape.zarr
```

## 3. Register — headless

Put landmark pairs (image pixels ↔ site micrometres) in `project.yaml`:

```yaml
mechscape_project:
  # ...
  register:
    method: landmark_affine       # or landmark_tps, contour_icp, manual
    image_landmarks_px: [[812, 1043], [2201, 990], [1560, 3120]]
    site_landmarks_um: [[-3120.4, 5980.1], [-1002.7, 5975.3], [-1890.0, 1120.6]]
```

```bash
mechscape run project.yaml --only register
```

The transform is written onto the store's coordinate graph as `registered`, and
its parameters (and, for TPS, the full control-point set) are recorded in
`attrs.mechscape.registration` — so the result replays exactly.

## 4. Register — interactively

Windows: double-click **`run-dev.bat`** (repo root) — it launches the service +
web app in two consoles, opens the browser, and pre-fills the dev token. Or
manually:

```bash
mechscape serve --port 8760          # prints a bearer token
cd mechscape-web && npm run dev       # http://localhost:5173
```

In the app: **Browse…** to the `project.yaml` / `.mscape.zarr` / sample folder,
then **pick landmarks** on the canvas (image point → matching site),
**Apply**. The browser posts the same `image_px` / `site_um` arrays step 3 used;
a subsequent `mechscape run` reproduces the transform byte-for-byte.

## 5. Use the result

```python
import spatialdata as sd

sdata = sd.read_zarr("c-d14-kj-2.mscape.zarr")
mech = sdata.tables["mech"]                       # AnnData: sites x channels
mech.obsm["spatial"]                              # µm, stage frame
mech.obsm["freq_sweep_storage_modulus"]           # n_sites x n_frequencies
sdata.images["tissue"]                            # lazy, multiscale
# everything resolves into the `registered` coordinate system
```

Legacy compatibility (the napari `omics_io` viewer):

```bash
mechscape export c-d14-kj-2.mscape.zarr          # -> c-d14-kj-2_OmicsLayer.yaml
```
