# Mechanical Parameter Integration

Status: first end-to-end implementation delivered on 2026-10-03. The sections
below remain the target design; they do not imply that every proposed feature
has shipped. See `mechanical-feature-validation.md` for verification and limits.

## Implemented Slice

- Extract model-aware, unit-checked parameter sets from completed saved workflow
  records, without rerunning fits or rewriting the imported table or geometry.
- Review output coverage and branch quality, select outputs, publish inactive or
  activate in Explore, and reversibly restore an earlier set or the legacy table.
- Browse parameter families and fixed-frequency channels; resolve the same values
  in point maps, scan rasters, observation queries, interpolation, and inspection.
- Inspect exact saved parameters, origin and quality alongside raw curves. When
  fitted traces were not retained, report that explicitly instead of recomputing.
- Compute complete-population summaries and linked histogram selections; export
  the requested population as CSV independently of table preview pagination.
- Preview analysis eligibility and missing-value policy; freeze values,
  coordinates, exclusions, groups, parameter references and policies before jobs.
  Saved analyses retain their input hash and data after active-set changes.
- Preserve parameter sets and frozen analysis inputs in portable snapshots.
- Review force-curve outliers and PCA populations with reversible exclusions,
  pinned evidence and restore actions. See `force-curve-qc.md` for scope and checks.

The broader plan is not complete. Per-niche re-fit publication, sample-level
cohort inference, cross-modal inferential workflows, robust permutation LISA,
legacy imported-set normalization, viewport population mode, large-fixture
performance gates and signed desktop release validation remain follow-up work.

## Product Decision

Treat a completed force-curve workflow as a producer of a **versioned mechanical
parameter set**, rather than a producer of an unstructured list of channels.

The same parameter reference must resolve to the same values, units, fit context,
and eligibility rules in a spatial map, distribution, niche inspector, analysis,
cohort, and export. Changing a view must not change a scientific result. Changing
the active parameter set must not rewrite an earlier analysis.

The user-facing term is **Parameter set**. The internal contract is
`MechanicalFeatureSet`; individual entries are typed `MechanicalFeature`s.

```text
Acquisition / managed raw curves
    -> frozen processing recipe
    -> immutable per-curve, per-branch fit records
    -> parameter extraction + semantic validation
    -> review coverage and quality
    -> publish an immutable parameter set
    -> Explore maps / distributions / groups / curve inspection
    -> explicit analysis input preview
    -> saved analysis with pinned inputs
    -> cohort / cross-modal comparison / export / snapshot
```

Publication reads existing results; it does not fit curves again. New derived
measurements require a separately versioned operation and validation.

## Current Integration Gaps

| Current code | Observed behavior | Required change |
| --- | --- | --- |
| `preprocess/curve_workflow.py:activate_run` | Projects elasticity, adhesion, and primary dynamic moduli; leaves pause parameters in curve records. | Extract all declared parameter families with explicit semantics, per-value origins, and quality. |
| `preprocess/curve_engine.py` and `pause_models.py` | Save rich branch metrics, control modes, models, units, and some reliability assessments. | Adapt these records without changing fitted numbers; retain unknown context as unknown. |
| `server/state.py:observation_matrix` | Resolves a channel name and optional frequency from the active table. | Resolve a pinned feature reference for every consumer. |
| `apps/desktop/src/app/App.tsx:ExplorerPanel` | Flat mechanical-channel list, collection-specific channel availability, shared frequency state. | Group parameters by mechanical family and select a precise model/branch/frequency context. |
| `inspector/NicheInspector.tsx` | Details use table values; curves use active workflow records and a separate re-fit system. | Link a displayed value to the exact record that produced it, not whichever fit is currently active. |
| `server/app.py:activate_fit` | Changes a per-site active-fit flag without projecting that fit into Explorer values. | Route explicit re-fit acceptance through parameter-set publication. |
| `results/ResultsDrawer.tsx` | Calculates summaries from loaded display points; may use an overview sample. | Query the complete requested population, with an explicit sampled-view mode when desired. |
| `analysis/guided.py` | PCA/clustering automatically impute missing values and drop low-coverage columns; Moran replaces missing values with a mean. | Make eligibility and missing-data handling explicit, reported, and operation-specific. |
| `server/app.py:create_analysis` | Saves channel names and parameters, but reads a mutable active table in the worker. | Freeze parameter-set, membership, exclusion, and coordinate inputs before queuing. |
| Cohort summary | Compatibility is an intersection of channel names; medians use `X`. | Compare semantic contexts and resolve the selected frequency and parameter-set version. |
| Table export | Includes active scalar/frequency values but no feature-level fit/QC lineage. | Export the same explicitly selected values and provenance used on screen. |

Existing collection and explicit frequency checks should remain. Existing recipe
fingerprints already exclude node labels and layout positions; publication
configuration must not change those fingerprints.

## User Workflow

### Import And Process

Keep the visual processing graph and its existing Results node. In that node's
inspector, add an **Outputs** section listing known mechanical parameters by
family. Recommended mechanical outputs are selected by default; diagnostic
outputs are available in an advanced section. No additional mandatory graph node
or scripting surface is needed.

Publication choices are separate from fitting settings. Selecting fewer outputs,
renaming a parameter set, or changing display units never requires another batch.
Preview shows parameter values, units, model/control context, and eligibility for
the representative curves alongside the existing annotated plots.

After a batch, show **Review parameters** with a compact table:

| Parameter | Model / control | Unit | Applicable | Finite | Accepted | Review | Failed / missing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Creep fast time | Double exponential / constant force | s | Actual count | Actual count | Actual count | Actual count | Actual count |

All counts come from saved records, not acquisition-grid estimates. Show
not-assessed quality separately. Selecting a count filters a table and spatial
QC preview, from which the user can open the corresponding curve.

**Use in Explore** publishes the reviewed set and selects it. **Keep for later**
leaves the current set active. Changing active sets is reversible; reverting a
view is not a new scientific calculation. A cancelled batch remains inspectable
but cannot be published as a completed set in v1. A completed batch with individual
scientific failures can publish its successful, applicable branch results.

For a new import, the final import review explicitly includes the chosen outputs
and publication policy. That consent can publish the first set when processing
finishes; show coverage before analysis. Subsequent batches never automatically
replace the active set. Preserve the existing import path without raw processing.

### Explore

Retain omics-class layer organization. Mechanical parameters are properties of
the Mechanomics measurement layer, not additional copies of its niche geometry.
The contextual feature browser should follow this hierarchy:

```text
Mechanomics
  Measurement niches / AFM scans
    Parameter set: Kidney workflow, version 2
    Elastic response
    Dynamic response
    Creep - constant force
    Relaxation - constant height
    Adhesion
    Fit quality [advanced]
    Acquisition and calibration [advanced]
```

Keep the tissue image in its existing layer hierarchy; publication does not move
images or reset layer visibility. Search matches parameter labels, aliases,
models, and units. Family sections collapse; favorites keep frequent parameters
one click away. Models and pause occurrences use menus; frequency appears only
for a frequency-dependent feature. Do not multiply layer rows for every metric.

The active context is always visible, for example:

```text
Creep fast time (s) | Double exponential | Pause 1 | Parameter set v2
Storage modulus (kPa) | 10 Hz | Parameter set v2
```

Show available models from saved results; choosing a model here switches values,
not the fitting algorithm. An unavailable context stays visibly unavailable;
never fall back to a different model, frequency, or imported measurement.

Each parameter entry shows coverage. The map legend includes units, model and
frequency when relevant, clipping, and quality counts. Default view shows finite
accepted, review-required, and not-assessed values, with distinct status markers
and legend counts. This preserves inspection of imported and legacy datasets
without claiming that their fits passed an assessment. Invalid, unacquired,
and not-applicable observations remain distinguishable neutral footprints or
outlined points, with explicit labels in the inspector. Quality overlays and
exclusions use symbols/outlines as well as color.

Use cividis for nonnegative magnitude features, a colorblind-safe diverging map
for signed responses, and a categorical palette for status/model maps. Offer log
only for positive values; report nonpositive counts rather than adding an
arbitrary offset. SI values remain unchanged when display units switch to kPa,
nN, or nm. Percentile clipping affects color only, never scientific eligibility.

Use the existing split-view mechanism for parameter comparison: two independent
feature references, one synchronized geometry/selection state. Share color
bounds only when quantity, units, and context are compatible. Default color
bounds use the full active collection, not the loaded rendering sample, and stay
fixed during pan/zoom; selection-relative scaling is an explicit choice.

### Inspector And Results

Clicking a niche shows its active mechanical family values and per-value status.
Selecting a value opens its exact branch, segment, fit version, fitting interval,
model, calibration, and warnings in Curves. Retain baseline/contact/adhesion
markers, residuals, held-channel trace, and pause-model parameters.

This deep link must work for an inactive historical set and for a mixed-origin
set. New runs retain enough fit/plot context to reconstruct the fitted trace from
saved coefficients and processing context without running an optimizer. If a
legacy record lacks that information or raw data is unavailable, show the saved
parameters and the explicit limitation; do not silently regenerate a fit with
the current engine.

The drawer provides Summary, Distribution, Table, and Provenance for the same
parameter reference. Population modes are **Collection**, **Viewport**, and
**Selection**, with an explicit quality filter. Server-side summaries resolve all
matching observations; rendering decimation is never the statistical population.
Report total, applicable, finite, eligible, excluded, and missing counts.

Distribution brushing selects niche IDs and highlights the same IDs in maps,
tables, and projections. **Analyze selection** carries the parameter reference,
collection, selection IDs, and quality policy into Analyze. Saving a group keeps
membership independent of the current feature; saving a threshold-based group
also records the originating parameter set and threshold recipe.

## Mechanical Feature Catalog

Start with existing measurements, not speculative physical conversions.

| Family | Published parameters | Canonical units | Important context |
| --- | --- | --- | --- |
| Elastic response | Static fitted Young modulus | Pa | Geometry, tip parameter, Poisson ratio, contact strategy, fit range, calibration. |
| Dynamic response | Complex-modulus magnitude, storage modulus, loss modulus, loss tangent, phase difference | Pa, Pa, Pa, 1, degree | Exact frequency, phase convention/offset, modulation range, mean indentation, contact validity. |
| Adhesion | Retract adhesion magnitude | N | Selected retract, tail reference, baseline correction; force minimum is a separate diagnostic. |
| Creep, single exponential | Response time, signed height amplitude | s, m | Constant-force control; measured height, not indentation. |
| Relaxation, single exponential | Response time, signed force amplitude | s, N | Constant-height control; measured force, not necessarily constant-indentation stress relaxation. |
| Double exponential, either pause | Fast time, slow time, fast amplitude, slow amplitude | s, s, response unit, response unit | Times and amplitudes remain paired and canonically ordered; no generic combined time. |
| Stretched exponential, either pause | Characteristic time, beta, signed amplitude | s, 1, response unit | Characteristic time is not interchangeable with the single-exponential time. |
| Regularized power law, either pause | Alpha, signed amplitude | 1, response unit | Fixed time reference, fit origin and window required; no exponential time constant. |
| Fit quality | Residual RMS, R-squared, SNR, parameter uncertainty, bound/identifiability flags | Response unit or 1 | Diagnostic role; only expose metrics actually available for that method. |
| Acquisition / calibration | Held force/height and span, baseline offset/tilt, contact position, cantilever calibration | N, m, N/m, m/V | Diagnostic/context role, not default biological-analysis features. |

Pause baseline offsets remain inspectable and can be explicitly selected as
advanced features. They are not default biological inputs because offsets depend
on instrument/reference conventions. Fit uncertainties are local fit diagnostics,
not biological confidence intervals.

Do not label piezo-height amplitudes as indentation, infer viscosity/compliance
from empirical pause fits, or claim that native methods are JPK-equivalent.
Material-model outputs from the separate legacy re-fit engine need their own
declared definitions and validation; similarly named parameters are not aliases.
See [the existing scientific-method notes](preprocessing.md).

### Identity And Multiple Results

Use stable namespaced quantity IDs, such as:

```text
mechanomics.elastic.young_modulus
mechanomics.dynamic.complex_modulus_magnitude
mechanomics.dynamic.storage_modulus
mechanomics.adhesion.retract_magnitude
mechanomics.creep.single_exponential.tau
mechanomics.creep.double_exponential.tau_fast
mechanomics.creep.stretched_exponential.tau_characteristic
mechanomics.relaxation.power_law.alpha
```

A concrete `feature_id` identifies a definition plus its resolved context within
a parameter set. Two nodes computing the same quantity must produce distinct
context entries unless an explicit reducer combines them. Recipe labels are
presentation, never semantic identifiers. Identify records using acquisition ID,
acquired curve index, stable niche ID, node ID, segment ID, and control-mode
occurrence. Never confuse grid position with acquired curve index.

Multiple pauses, repeated frequencies, or extend/retract fits are not reduced by
"first", "last", or dictionary overwrite. Default to an explicit occurrence;
advanced aggregation creates a versioned derived feature recording the reducer,
contributing records, exclusions, and dispersion. Do not interpolate missing
frequencies as if they were acquired observations.

If an older saved record already collapsed repeated results or omitted their
segment context, extraction cannot recover that lost distinction. Mark the
context unresolved and restrict comparison; a new run is needed for fully
identified occurrences. Add context metadata to future records without changing
their fitted values. Infer a legacy model only from an unambiguous operation and
frozen recipe, never infer a pause control from its label or order.

Static Young modulus and dynamic complex-modulus magnitude have separate IDs,
even though current workflow metrics reuse `young_modulus`. Distinguish them by
the producing operation and frequency context. Keep old channel names through a
compatibility resolver, not by silently renaming their persisted data.

## Contracts And Storage

Extend Python contracts and generated/verified TypeScript contracts with:

| Contract | Required content |
| --- | --- |
| `MechanicalFeatureDefinition` | Quantity ID, definition version, label, family, role (`measurement`, `diagnostic`, `context`, `derived`), canonical unit, allowed display units, signedness, model/control requirements, domain and compatibility rules. |
| `MechanicalFeature` | Feature ID, definition reference, actual model/response/control, producing node, occurrence, optional frequency, fit-window/time-reference context, applicable observation scope. |
| `MechanicalFeatureSet` | Immutable ID/hash, schema version, completed state, source run(s), recipe hash(es), engine/provider versions, observation-index hash, feature catalog, extraction version, coverage and parent-set lineage. |
| `FeatureValueOrigin` | Per-value source run/fit record, curve index, node, segment, input hash, context/calibration reference, and origin (`native`, `imported`, `legacy_refit`, `derived`). |
| `FeatureReference` | Exact parameter-set ID/hash and feature ID; no unresolved `latest` reference in saved scientific operations. |
| `FeatureEligibilityPolicy` | Allowed assessment states, user exclusions/reasons, missing-value policy, and frozen quality-assessment version. |
| `AnalysisInputSnapshot` | Feature references, exact membership/exclusions, transforms/geometry revision, input hash, transformations, imputation/scaling settings, independent-unit metadata, and deterministic seed. |

Example proposed analysis input fragment, not an existing API payload:

```json
{
  "schema_version": "1.0",
  "feature_refs": [
    {
      "feature_set_id": "<published-set-id>",
      "feature_set_hash": "<content-hash>",
      "feature_id": "<creep-double-fast-pause-1-context-id>"
    }
  ],
  "scope": {"collection_ids": ["<collection-id>"], "selection_snapshot_id": "<id>"},
  "eligibility": {"quality": ["accepted"], "exclude_user_flagged": true},
  "missing_policy": "complete_cases",
  "coordinate_snapshot_id": "<registered-geometry-revision>",
  "seed": 0
}
```

Keep per-curve fit JSON as the scientific evidence. Materialize a compact,
immutable feature payload using the existing managed ZIP-backed Zarr approach
where practical: float64 SI values, validity/assessment arrays, stable niche-ID
index, and dictionary-encoded origin/context references. Null/NaN is distinct
from zero; statuses explain missingness. The renderer can use float32 buffers,
but analysis and export use stored values, not rounded tooltip numbers.

Use a project-owned namespace under `preprocessing/features/`, with immutable
set manifests/payloads and one atomic active-set pointer. Do not place arbitrary
arrays in SpatialData's image/table namespace. Geometry stays in the existing
observation table and registration records; join by stable IDs, not row position.
Pin an immutable geometry revision when an analysis depends on coordinates.

An AnnData analysis matrix can be assembled from chosen features on demand.
Keep status/origin arrays outside `AnnData.layers`; layers are aligned to `X`
and should not be used for unrelated metadata shapes, as specified in the
[AnnData contract](https://anndata.readthedocs.io/en/stable/generated/anndata.AnnData.html).
This is a design choice, not a requirement to upgrade the installed dependency.

### API Surface

Use the existing authenticated sidecar transport and job events. Proposed routes
are host-owned; these are additions, not claims about currently available APIs.

| Route | Purpose |
| --- | --- |
| `GET /projects/{key}/feature-sets` | List published sets and the active reference. |
| `POST /projects/{key}/preprocessing/runs/{run_id}/features/preview` | Return the declared catalog, context gaps and exact coverage/QC for output review. |
| `POST /projects/{key}/feature-sets` | Extract/validate selected outputs as a cancellable publication job; return set/job IDs. |
| `POST /projects/{key}/feature-sets/{id}/activate` | Switch a completed set using an expected project revision. |
| `POST /projects/{key}/features/query` | Resolve typed references and an explicit population into paged Arrow value/status/origin columns. |
| `POST /projects/{key}/features/summary` | Exact full-population statistics/histogram under the same query and policy. |
| `POST /projects/{key}/analyses/preview` | Validate references, membership, eligibility, context compatibility and operation-specific inputs. |

Extend existing analysis creation with `feature_refs`, explicit scope/policy and
a server-owned preview/input-snapshot reference. Revalidate and freeze its inputs
before enqueueing; never trust a client-provided accepted count or source hash.
Extend curve inspection with parameter-set/feature context so historical values
resolve to their producing record. Keep existing channel/frequency routes through
the compatibility adapter while browser and Electron clients migrate.

### Publication And Activation

Validate units, contexts, IDs, finite values, and hashes before committing a set.
Write to a staging area, reopen and verify it, then commit the manifest/payload
and atomically switch the active pointer under a project write lock. Compare the
expected project revision to prevent a stale review from activating after another
edit. Cancellation/crash before commit leaves the prior set usable; recovery
cleans or resumes the staged extraction without fitting again.

Cache keys include set hash, feature ID, eligibility, scope, and geometry revision
where relevant. Update summary, collection availability, niche values, scan
rasters, interpolation inputs, and drawer statistics from one resolver. Avoid
separate copies of channel availability that reset a newly selected parameter.
Invalidate only affected caches; switching feature colors does not reload curves.

Imported values retain an explicit imported origin. A raw-workflow set does not
silently fill failed fits with vendor measurements. An optional mixed-origin set
requires explicit consent and per-value lineage. Re-fit acceptance creates a new
set with parent references and only the accepted replacement contexts; unsupported
families are not borrowed from a different fit without disclosure. Restoring
imported measurements selects their set rather than erasing workflow results.

Existing imported/workflow active-table behavior remains behind an adapter until
every consumer uses the resolver. Any compatibility materialization is a cache,
not the authority for versioned scientific inputs.

## Quality And Applicability

Keep three independent dimensions:

| Dimension | Values / purpose |
| --- | --- |
| Acquisition/applicability | Acquired and applicable; unacquired; missing modality/segment; unsupported or unknown context. |
| Numerical result | Finite result; fit/branch failed; upstream dependency failed. |
| Quality assessment | Accepted; review required; not assessed, with reasons and assessment version. |

User exclusion is a separate reversible flag, not a mutation of these dimensions.
Do not infer accepted quality from node status `done`, absent warnings, or a finite
number. Legacy fits without an assessment remain **Not assessed**. If the user
includes them, the analysis records that explicit policy. A new assessment of an
old fit creates a new assessment record, not an edited historical fit.

Adapters are engine-specific. In the current additional pause models,
`fit_valid=false` with identifiability/bound/SNR warnings can mean a finite fit
requiring review, not an optimizer failure. Preserve those numbers for diagnostic
inspection and map their assessment explicitly. Conversely, an unrelated
whole-curve accepted status cannot manufacture a missing per-feature assessment.

Evaluate eligibility along the producing branch and its actual dependencies.
A failed contact fit can block contact-dependent elastic/dynamic measurements
without hiding an independently fitted pause or adhesion result. Conversely,
invalid calibration blocks quantities that require that calibration. A single
whole-curve QC string is not sufficient for parameter eligibility.

Explorer permits inspection of review-required fits; analysis defaults to
accepted values and applies workspace exclusions. Legacy-only sets require an
explicit not-assessed inclusion choice before inferential execution. Invalid
parameters never become valid through a display toggle. Retained finite rejected
fits can be inspected in a diagnostic view but are not eligible scientific inputs.

Display per-feature coverage before combining parameters. Show why each row is
excluded and allow saving those rows as a QC group. Spatial interpolation uses
eligible measured values and carries the feature-set/QC reference; interpolated
pixels never become additional measured niches or independent observations.

## Analyze And Cohort

### Guided Input Builder

Use the same family browser as Explore, with units and compatible contexts.
Recommended inputs contain mechanical measurements, not every numeric metric.
Elastic-only, dynamic-at-one-frequency, creep-by-one-model, and combined-response
presets are starting selections that the user reviews. Never automatically choose
an arbitrary frequency or include baseline/contact/calibration diagnostics in PCA.

The backend preview returns the actual eligible population, per-feature coverage,
pairwise/intersection counts, discarded columns, independent-unit counts, and
blocking compatibility issues. Display this before Run. Freeze these inputs when
queuing; do not resolve the active set later inside the worker. A version switch
shows an input-version difference on previous results; those results remain
available and reproducible, not overwritten or mislabeled as corrupt.

The user's current lasso/selection must be carried explicitly into the request;
it cannot remain only a visual highlight. Reject overlapping independent groups
or require a deliberately paired design. Handle empty, constant, and insufficient
inputs before running and report those reasons.

### Missing Values And Transformations

Group summaries use per-feature eligible cases and report each denominator.
Correlations show pairwise eligible counts and missingness. PCA/clustering default
to complete cases with a visible retained-row count. Offer median imputation only
as an explicit exploratory option; save fitted imputation/scaling parameters,
identify imputed observations, and support a complete-case sensitivity comparison.
Do not silently drop columns. Block execution when the selected policy leaves
insufficient or degenerate inputs, instead of inventing replacement values.

Physical units are normalized to SI before computation. PCA/clustering explicitly
standardize feature scales; logarithmic transforms apply only to positive
features under a recorded rule. Signed amplitudes are not made positive
automatically. Display log/color clipping is separate from analysis transforms.

### Supported Analysis Surface

| Operation | Integration requirement |
| --- | --- |
| Group / ROI comparison | Distribution, medians, effect size, uncertainty and valid multiple-testing correction; independent experimental unit and pairing declared. |
| Channel correlation | Pairwise eligibility and scatterplot brush linked to niche IDs; exploratory within-sample association separated from cohort inference. |
| PCA / clustering | Curated feature references, explicit transformation/scaling/missingness, deterministic settings; linked loadings/scores/groups. |
| Moran / LISA | Sparse, documented weights on eligible observations; no mean-filled missing sites; record weights, coordinates, null hypothesis, permutations and seed. |
| Variogram | Calibrated frame/unit, eligible measured values, bounded-memory pair handling, lag support/pair counts, no pooling separate specimens into one geometry. |
| Parameter-set comparison | Paired same-curve deltas and coverage/QC changes; matching semantic contexts, explicit noncomparable cases. |

Current local Moran scores are not significance-qualified hotspots. Until
permutation inference and an explicit multiple-testing policy are validated,
label them as local scores only. Use a tested spatial-statistics implementation
such as PySAL rather than expanding the prototype formulas; its local Moran API
provides weights alignment, permutation inference and controlled seeds.
[PySAL local Moran contract](https://pysal.org/esda/stable/generated/esda.Moran_Local.html).
Permutation count, tail convention, correction family, disconnected components,
duplicate coordinates, and zero-variance inputs need explicit validation.

Pair counts and neighborhood graphs must not require an unbounded dense N-by-N
matrix. No correlation, hotspot, or group p-value should claim independent
biological replication merely because many niches were acquired.

### Model Comparison

Keep side-by-side model comparison as an advanced, saved result, not automatic
best-model selection. Require the same raw curve, response, selected samples,
time origin, and likelihood/normalization convention before comparing an
information criterion. Current additional-model AICc is not a universally
available score for old single-exponential records. Add a separately versioned,
consistent diagnostic if comparison is needed; do not compare absent or
incommensurate values or mutate old fits. Never invent a common time constant
across the four pause models.

### Cohort Compatibility And Replication

Replace channel-name intersection with compatibility reports. Match quantity and
definition version, response/control, model, occurrence/protocol, frequency,
units, geometry/calibration assumptions, and meaningful fit-window/time-reference
context. Unit conversion is allowed for the same quantity; different models or
uncertified native/vendor methods are not silently pooled. Engine/recipe
differences remain visible and require an explicit validated compatibility rule,
stratification, or a saved sensitivity analysis.

A cohort pins each sample's parameter-set reference. Sample/subject/specimen,
condition, acquisition batch and scan collection remain separate metadata.
Experimental-unit IDs may be shared by multiple sections or projects. The user
declares the independent unit; a project file is not automatically a biological
replicate. Default cohort inference aggregates within that unit or uses a
validated hierarchical/paired method. Report both niche counts and independent
unit counts; do not interpret thousands of curves as thousands of subjects.
This follows the distinction between experimental and observational units in
[Lazic et al.](https://journals.plos.org/plosbiology/article?id=10.1371/journal.pbio.2005282).

Within one sample, ROI comparisons can remain descriptive. Inferential claims
need a justified spatial/block resampling design or independent replication;
the existing per-niche Mann-Whitney test is not automatically sufficient.

## Multimodal Integration

Expose mechanical features through the same host-owned feature-reference
interface as gene expression and IF summaries, while retaining modality-specific
definitions and sparse storage. Plugins declare typed outputs that the host
validates; publication does not permit plugin renderer code or bypass sandbox
requirements. Saved features remain readable without the originating plugin.

Cross-modal analysis resolves a saved **mapping** between niches, spots, cells,
or ROIs. Record source/target layer IDs, exact registered geometry revisions,
transform ID, matching/overlap rule, distance/support thresholds, contributing
IDs, counts, quality/exclusions, and reducers. Do not equate a spot and a niche or
duplicate one mechanical measurement across many spots as independent replicates.

Use current registered/manual positions shown by DeckGL, not stale original
acquisition coordinates. A registration edit creates a new mapping/result;
older analyses keep their original mapping. Without a calibrated common metric
frame, pixel-space viewing/alignment is allowed but physical-distance results
are blocked. Presence of similarly named real folders is not evidence that they
represent the same tissue section; use a known-aligned fixture for numerical
validation.

## Exports, Snapshots, And Performance

CSV/Parquet exports use the selected feature references, population, frequency,
quality policy and unit choice. Include IDs, applicability, assessment, origin
and source-fit reference. Offer wide tables for selected contexts and long tables
for all contexts; include a feature dictionary and provenance JSON where a CSV
cannot carry rich metadata. Do not export all rows under a selection-only label.

Snapshots include published parameter sets, definitions, assessments, referenced
fit/provenance records, exact analysis inputs/results, and mapping/transform
versions. Complete snapshots also retain managed curves; compact snapshots
remain inspectable/analyzable for derived values but clearly limit re-fitting.
Snapshots include no executable plugin packages. Existing read-only handling
remains; editable-copy creation preserves all hashes and references.

Query only requested feature columns using paged/bounding-box observation access
and Arrow where already supported. Reuse DeckGL geometry; update value/color and
status buffers without curve reads. Cache summaries by complete scientific
context and population. Report sample/LOD mode explicitly; return cancellation
and progress through the existing job center. Cache/generated raster data must
remain reproducible from the immutable feature payload and geometry reference.

## Implementation Sequence

| Phase | Scope | Release gate |
| --- | --- | --- |
| 1. Catalog and extraction | Add typed feature contracts and a host-owned registry; extract existing elasticity/dynamic/adhesion/pause metrics and branch quality; wrap imported values. | Exact agreement with saved fit values/units/context; no fitting or source mutation. |
| 2. Publish and resolve | Add reviewed, atomic parameter-set publication, reversible active pointer, shared resolver and legacy-channel adapter. | Reopen/restore/partial-origin/cancellation tests; registered coordinates and groups unchanged. |
| 3. Explore | Family browser, context selector, quality overlay, exact curve links, server-side drawer summaries and version-aware scan/interpolation inputs. | Real Kidney/Lung end-to-end selection and all supported model contexts; no overview-sample statistics disguised as full data. |
| 4. Analyze | Backend eligibility preview, pinned input snapshots, explicit missingness/scaling, exclusion enforcement and curated PCA/cluster inputs. | Every result/export matches its preview; switching active sets cannot change a queued or saved analysis. |
| 5. Re-fit, cohort and multimodal | Accepted re-fit publication, semantic cohort compatibility, experimental-unit handling and versioned cross-modal mappings. | No mixed-model pooling, pseudoreplication claims, stale coordinates or uncalibrated physical-distance results. |
| 6. Delivery | Snapshot dependency closure, provenance-rich exports, migration/recovery and performance/accessibility validation. | Complete/compact reopen and input-hash reproducibility; failures do not corrupt the prior active set. |

Primary implementation boundaries, relative to the workspace:

```text
mechscape/preprocess/recipes.py              existing recipe identity preserved
mechscape/preprocess/curve_workflow.py       publication adapter
mechscape/preprocess/features.py             new catalog/extraction/resolution
mechscape/server/contracts.py               typed feature/input contracts
mechscape/server/preprocessing.py           review/publish endpoints
mechscape/server/state.py                   shared feature query resolver
mechscape/analysis/guided.py                eligibility-aware input adapter
mechscape/server/app.py                     pinned jobs, cohorts and exports
mechscape/io/curves.py                      exact-record inspection/re-fit bridge
apps/desktop/src/api/client.ts             synchronized contracts
apps/desktop/src/features/preprocessing/*           outputs and publication review
apps/desktop/src/app/App.tsx                   Explorer integration, no shell redesign
apps/desktop/src/features/inspector/*               feature-to-curve linkage
apps/desktop/src/features/results/ResultsDrawer.tsx exact population summaries
apps/desktop/src/features/analysis/*                curated inputs and backend preview
apps/desktop/src/features/cohort/*                  compatibility and unit-level reporting
```

Reuse current forms, selection state, job center, registration, and the ZIP-backed
managed storage pattern. This is not a new pipeline engine, a second spatial
renderer, or a generic dashboard framework.

## Migration And Verification

Existing projects can backfill feature sets from saved records without raw data
or an optimizer. Preserve the original table, recipes, run IDs/hashes, fit numbers,
and annotations. The active legacy run resolves to a corresponding set once it
is reviewed; merely opening a project does not change its scientific active
state. Older records with missing mode, window, or QC context remain explicitly
unknown and cannot be promoted by guessing from a label or pause order.

Keep old `channels` analysis requests through an adapter that resolves and pins
the old semantics; never reinterpret them as new model-specific features. New
requests use feature references. Existing saved analyses lacking input hashes
remain viewable and labeled **Legacy input provenance**; do not claim their
historical values can be reconstructed exactly from the current active table.

Verification must include:

1. Contract tests for Python/TypeScript catalogs, value/quality payloads and jobs.
2. Golden extraction tests for both pause controls and all four models, duplicate
   nodes/segments/frequencies, negative amplitudes, units, and fast/slow pairing.
3. Branch failure tests: rejected contact cannot hide independent valid pause or
   adhesion values; invalid upstream calibration blocks dependent quantities.
4. Legacy/partial-origin tests: not-assessed is not accepted, failed new fits do
   not inherit vendor values, and unprocessed rows never claim a new-fit origin.
5. Atomicity tests for cancellation, low disk space, stale revisions and sidecar
   crashes during publication; the prior active set remains readable.
6. Scientific-input tests for empty/constant inputs, explicit imputation,
   discarded columns, group overlap, exclusions, frequency mismatch and immutable
   selection/coordinate membership snapshots.
7. Real-data validation on separate copies of Kidney_WTI_HQ and Lung-HQ:
   compare each published value to the saved producing fit, inspect both pauses,
   brush distributions, select niches, open exact curves, run eligible analyses,
   and verify exports. Record source hashes before/after; preserve existing active
   user runs. Reuse the Kidney manual JPK tables only for semantically matched
   quantities and validated context; publication is not JPK-equivalence proof.
8. Complete/compact snapshot reopen with identical values, units, quality,
   hashes and saved analysis inputs; historical inspection with unavailable raw
   files remains clear about its limits.
9. Cohort and known-aligned multimodal fixtures for compatibility, independent
   units, registered manual positions, mapping lineage and calibration gates.
10. Browser/Electron interaction tests for version switching, linked selection,
    keyboard/focus operation and 200% text scaling. Measure interaction latency
    and memory on representative large fixtures; column switches must not parse
    all curves or allocate dense all-pairs matrices.

The first usable increment is phases 1-3 plus the minimum phase-4 eligibility
and input-pinning safeguards. Do not expose newly published features to the
existing automatic-imputation analysis path without those safeguards.
