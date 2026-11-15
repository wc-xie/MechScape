# Sample-Based Multimodal Organization

## Identity And Layout

A study contains biological samples. Each sample has a stable identity, optional
specimen and tissue-section identifiers, and one or more modality acquisitions.
An acquisition is not an independent biological replicate. WTI, HQ, QI, and
microrheology projects can refer to one sample while retaining separate spatial
frames and their original processing history.

MechScape adds a metadata-only catalog alongside the current source folders:

```text
omics_data/
  catalog/
    library.yaml
    studies/<study-id>/study.yaml
    samples/<sample-id>/sample.yaml
    discovery-report.json
  By-Tissue/<tissue>/<acquisition-or-stain>/...
  By-Project/Mechscape_Paper/<study>/<group>/<sample>/...
```

## Sample-Root Projects

New raw imports publish an editable project in the biological sample folder:

```text
By-Tissue/Testicle/
  project.yaml
  sample.yaml
  workspace.json
  data.mscape.zarr/
  results/
  spatial_mechanomics-WTI_HQ/
  spatial_transcriptomics/
  histology/
```

`project.yaml` identifies the primary store and contains relative pipeline input
paths. `sample.yaml` owns curated biological metadata and modality associations.
`workspace.json` owns groups, exclusions, imported modality layers, registration
versions, and view state. Scientific arrays and their versioned processing
records remain inside their existing store; `results/` is reserved for exports.
Empty modality folders are not created automatically.

In **Browse samples**, select an existing acquisition project and choose
**Use sample root**. This creates root metadata and copies workspace state,
without moving the store or raw files, changing scientific arrays, or rerunning
analysis. The root project refers to the nested legacy store by a relative path.
The old workspace sidecar is retained as recovery data; updated MechScape reads
and writes the root workspace even when opening the old Zarr path. Close older
MechScape versions before adopting, since they cannot synchronize root state.

Open the sample folder, its `project.yaml`, or the **Sample project** entry in
the library. Recent projects use the sample root. Conflicting projects or
workspace files are not overwritten. A sample root has one primary project;
other acquisition projects remain separately accessible and are not merged into
the primary coordinate frame. Once a root project exists, attach modalities to
that project instead of starting a duplicate import.

For coarse paper studies with sample-specific AFM folders and a shared ST
directory, the AFM sample folder remains the project root. MechScape never
promotes the shared study parent to one biological sample. Root metadata can
refer to those external associated sources through the dataset catalog; it does
not establish same-section alignment or copy those sources.

Source paths are relative to `omics_data`; sample manifests resolve that root
relative to their own location. Moving the entire dataset preserves identities
and references. Raw/vendor files, processed TSVs, legacy YAML, existing Zarr
stores, fit results, and registration matrices are not moved or rewritten.
Study names and folder spellings are preserved rather than silently renamed.

## Discovery And Curation

Discovery recognizes existing mechanomics folder variants, Masson/Sirius-red
histology, fluorescence, spatial transcriptomics, and metabolomics sources.
Shared transcriptomics directories are split into individual samples; aggregated
and deprecated data are not treated as new samples. Only case and separator
differences are normalized when proposing mechanomics/transcriptomics matches.
Token ordering is never changed to invent a pairing.

The shared single-cell dataset is a study reference, not a spatially matched
sample. Metabolomics CSVs are cataloged per sample, but the current release does
not offer a metabolomics importer or cross-modal numerical analysis for them.

Sample and acquisition counts are refreshed from the current folder layout;
they are not fixed release metadata. Specimen IDs and section IDs are
intentionally unset when not supplied. Folder placement and matching names do
not prove that measurements came from the same specimen or tissue section.

Use **Browse samples** on Home, in the import wizard, or in the workspace toolbar.
Search by sample, tissue, group, or specimen and filter by study/modality. Choose
an individual AFM acquisition to import, or open a detected existing project.
Edit sample metadata without renaming the vendor files. **Save catalog** rescans
sources and refreshes project/image references while retaining curated metadata.
After reorganizing sample folders, use **Save catalog** to replace stale index
entries. Browsing a folder inside `By-Project` or `By-Tissue` is a filtered view
of the collection catalog, not an independent sample-identity namespace. Old
subfolder catalog files are retained, but the collection index is authoritative.
Sample-specific ST folders (including the existing `spatial_transcriptonics`
spelling) are modality acquisitions of their parent sample. Only generic shared
ST/MSI containers use the coarse-study pairing rules.

Raw import accepts an individual sample folder or an AFM acquisition. Selecting
a study containing multiple sample folders is rejected rather than merging
their coordinate frames. Changing the raw source clears previous acquisition,
calibration, collection, and preview settings. Folder picking works in both the
browser and the desktop app. The **Omics** step lists sample-scoped acquisitions
and lets users select supported sources before starting import. AFM is the
primary coordinate frame for a new project. Existing root projects reuse their
AFM data and saved results; only selected additional omics are imported.
Interrupted new imports are discovered next to the root destination store.
Completed modality imports are reused on retry, and changed source files are
reported instead of silently replacing existing data.

Supported additional sources are 10x H5 plus `Spatial-Projection.csv`, linked
SVS/OME-TIFF histology or multiplex IF images, and paired SCiLS coordinate and
spectrum CSV exports. Nested exports and individual regions are listed
separately. Unsupported or incomplete sources remain visible with disabled
import controls and an explicit reason. See [SCiLS import](scils-import.md).

Projects opened or imported through the library retain a typed, pinned sample
binding in their workspace. Existing projects remain compatible. Snapshots carry
the identity and declared source associations even when the original catalog is
offline; a reference alone does not package unimported source data. Library
discovery prefers root sample metadata, and **Save catalog** indexes adopted
root manifests while preserving their curated metadata.

## Registration And Cohorts

Histology and fluorescence images can be added using the existing microscopy
workflow. Transcriptomics imports are prefilled from the associated source and
use an explicit registration preview/commit workflow. After import, the wizard
opens **Register sample layers** with separate actions for the AFM tissue image,
ST/MSI spots, and each microscopy image. Multiple image files can be selected in
the Omics step rather than importing the first file silently.

ST/MSI registration supports affine (4+ pairs), TPS (6+ pairs, configurable non-negative
smoothing), similarity, rigid, and manual affine. TPS previews and registered
spot overlays use the full saved nonlinear transform, not its affine component.
Source coordinates remain unchanged and versions can be activated or deactivated.
Residual RMS is a landmark fit diagnostic, not proof of anatomical correspondence;
an interpolating TPS can have zero training error without accurate alignment.
Microscopy retains its manual affine, landmark affine and TPS controls.

Every discovered cross-modal section relationship starts as `unknown`. There is
no automatic transform activation. The transcriptomics examples retain pixel
coordinates and unknown physical calibration. Adding a catalog source does not
enable physical-distance analysis or reinterpret pixel values as micrometers.

Cohorts can select existing projects through the same sample library. New cohort
records retain sample/acquisition IDs and specimen/section metadata. Repeated
project paths and multiple acquisitions of the same linked sample are rejected
as independent cohort samples. Existing saved scientific results are unchanged.
Repeated physical samples copied under different folder branches cannot be
proven identical from names; curate specimen identity before independent-sample
statistical comparisons.

## Portable Manifest

```yaml
dataset_root: ../../..
sample:
  schema_version: '1.0'
  id: 28321cff20f3aa70
  name: c-d3-kj-2
  study_id: <stable-study-id>
  study_name: Spatial Mechanomic-spatial_transcriptomics
  tissue: ''
  group: ''
  specimen_id: ''
  section_id: ''
  condition: ''
  notes: ''
  acquisitions:
    - id: <stable-acquisition-id>
      name: c_d3_kj_2
      modality: spatial_transcriptomics
      path: By-Project/Mechscape_Paper/Spatial Mechanomic-spatial_transcriptomics/spatial_transcriptomics/c_d3_kj_2
      relationship: unknown
      association_basis: sample_name_match
      pixel_size_um: null
```

The placeholders above illustrate the schema; generated manifests contain valid
stable IDs. Metadata contracts reject duplicate acquisition IDs, escaping paths,
external symlinks, malformed YAML, and nonpositive calibration values. Library
commands are authenticated local operations.

For scripted discovery, `python -m mechscape.samples omics_data --write` performs
the same metadata-only operation as **Save catalog**.
