# SCiLS CSV Import

Import through the sample wizard's **Omics** step, through **Browse samples**,
or through **Explore > Layers > Import SCiLS metabolomics**. Select the
coordinate CSV, not the spectrum file. Source files remain unchanged.

## Supported Exports

- `<region>.csv`: `Spot index;x;y` coordinate table.
- `<region>-<normalization>.csv`: `m/z;Spot <id>;...` spectrum table. The
  repository examples use `-Root Mean Square.csv`.
- Optional `<region>_Metabolomics_OmicsLayer.yaml`: an explicit
  `SpatialMetabolomics.niches_properties.physical_scale: um` declaration.

Comment metadata, BOMs, quoted fields, and semicolon/comma/tab separators are
handled by CSV parsers. Exactly one spectrum export must match a region.
Folders containing several regions require an individual coordinate file;
sample discovery lists each region separately. The original SCiLS region and
source-file metadata must agree when present.

Spot columns are joined by identifier, never by row order. The coordinate IDs
must exactly match spectrum IDs after either zero or one is subtracted. The
repository's readme documents the one-based spectrum / zero-based coordinate
convention; the detected offset is saved in provenance. Duplicate, unmatched,
or invalid IDs fail import instead of silently shifting molecular values.

## Scientific Semantics

The spot-by-m/z matrix is ingested in float64 without re-normalizing or rounding
the exported intensities. Root Mean Square is a recorded source normalization,
not a new MechScape processing step. Metadata, exact source coordinates, m/z
values, spectrum IDs, total intensity, and detected features are retained in a
separate project-owned SpatialData table. Existing AFM tables are not replaced.

Physical coordinates are accepted only when explicitly declared by the
companion metadata. Without that declaration, units remain unknown. Origin and
cross-modal alignment are never inferred from filenames, folder proximity, or
spot spacing. Imported regions start unregistered even when they declare
micrometre units.

The source view supports spot inspection and m/z coloring. Ion queries sum only
exported features within the requested ppm tolerance; they do not interpolate
spectra, identify metabolites, or assign compound names. No matching feature
returns a visible error. The detailed ion viewer exposes the tolerance, matched
feature count, and actual intensity unit. Source-view quick search uses 10 ppm.

Affine, manual affine, TPS, similarity, and rigid registration use the same
preview/explicit-commit/version activation workflow as ST. Registered MSI spots
are shown in their own **Spatial metabolomics** layer class and can overlay
mechanomics, ST, and microscopy. TPS retains the full nonlinear transform.
Source coordinates and exported intensity values remain immutable.

## Boundaries

This importer accepts exported CSV pairs, not proprietary `.slx` projects,
imzML, or ion-image TIFFs. It currently rejects non-finite/negative intensities,
duplicate m/z features, matrices over 50 million values, or regions over
100,000 spots. CSV parsing and intermediate Zarr writes are chunked and
cancellable. SpatialData currently loads tables eagerly on reopen, so the
matrix limit bounds that memory cost. Interrupted unpublished writes are not
presented as completed layers. Completed imports are reused on retry; changed
source files are reported rather than overwritten.

The bundled importer is trusted MechScape code. It does not enable untrusted
plugin execution. Snapshots contain imported data and the dependency lock,
never plugin executables.

Bruker's [SCiLS product documentation](https://www.bruker.com/en/products-and-solutions/mass-spectrometry/ms-software/scils-lab.html)
describes the supported vendor export ecosystem; the parser is validated
against the actual exported CSV layout shipped in this repository.
