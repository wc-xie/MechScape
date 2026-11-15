# AFM Coordinate Registration

*Scope: JPK force-map centres and BioAFM optical mosaics in the Mechanomics preprocessing pipeline.*

---

## 🧭 Canonical frame

Images and measurement sites share the **sample-surface** frame in micrometres. The persisted key remains `stage_um` for compatibility, but it no longer means the raw motor-stage translation.

For a map grid centre \(G\), the registered point is

\[
q_{surface} = T_{surface}^{-1} T_{tipbase} G.
\]

With the identity linear transforms used by the current organ datasets, this reduces to

\[
q_{surface} = B_{tipbase} + G - S_{motor}.
\]

An optical tile begins at `camera_region_origin - motor_stage_position` in the same frame.

```mermaid
flowchart LR
    accTitle: Sample Surface Registration Flow
    accDescr: JPK map metadata and optical calibration metadata are independently transformed into one sample-surface frame before points are overlaid on the reference mosaic

    grid[📥 Read map grid centre] --> tip_world[⚙️ Map tip to world]
    tree[📥 Read coordinate tree] --> tip_world
    tip_world --> map_surface[⚙️ Invert surface transform]
    calibration[📥 Read camera region] --> tile_surface[⚙️ Subtract stage motion]
    map_surface --> overlay([✅ Registered overlay])
    tile_surface --> overlay
```

## 🔧 Corrections

- `tools/jpkreader` now composes the JPK coordinate tree, includes the grid-centre displacement, and exposes `surface_position`. `stage_position` remains an alias.
- `tools/bioafm_image_merger` now subtracts stage motion and corrects camera mirroring along x.
- `mechscape/io` now recursively discovers JPK files and ignores macOS `._*` AppleDouble sidecars.
- The Napari registration tool converts between physical `(x, y)` and array `(y, x)` order explicitly.

Existing mosaics without `coordinate_frame: sample-surface` use the legacy inverted convention. Regenerate them from the optical calibration tiles before combining them with newly extracted points.

## ✅ Dataset validation

Validation used the latest [Microrheology-Organs-0903 dataset](../../omics_data/data/mechanomics/core/Microrheology-Organs-0903/).

| Check | Result |
| --- | ---: |
| Real force maps | 710 |
| Maps with reference mosaics | 700 |
| Map centres inside mosaic bounds | 699 / 700 |
| Optical calibration files | 456 |
| Usable image tiles | 426 |
| AppleDouble sidecars counted | 0 |

The remaining Intestine_2 centre is 7.8 µm beyond the lower mosaic edge; its 100 µm scan footprint still overlaps the image. The organ calibration fits have sub-micrometre residuals: about 0.15 µm for Colon, Intestine, and Lung, and 0.44 µm for pancreas.
