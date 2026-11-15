# Visual Force-Curve Preprocessing

The import wizard now offers an optional typed processing graph between input
review and project creation. Existing imports without processing remain available.

## Workflow

1. Import a tissue folder and choose the scan collections.
2. Configure the native workflow or inspect a local JPK processing template.
3. Select calibration, baseline range, contact threshold, tip geometry, pause
   response, modulation trend and phase, and retract segment in the node inspector.
4. Preview representative acquisitions. Browse additional acquisitions and curve
   indexes, inspect each stage, and toggle fit residuals before opting into a batch.
5. Choose managed curves (default) or linked vendor sources and start the import.
6. Review result channels and per-niche QC. The Process area can create further
   versions, retry failures, activate a completed version, or restore imported values.

### Import JPK Processed TSVs

At the force-curve step, select **JPK processed TSVs**, choose the exported TSV
folder, then select **Import JPK TSVs**. This skips native curve preview and batch
fitting; it does not run the imported JPK processing template. Nested export
folders and a folder containing TSV files directly are both supported.

Keep the raw JPK acquisition folder selected in Source: acquisition timestamps
match each TSV to its scan, and raw metadata supplies grid geometry and placement.
Only the explicitly chosen TSV folder is searched for measurements. Every selected
scan needs a matching export with the expected pixel count, recognized mechanical
columns, valid position indices (if present), and valid coordinates (if present).
Use Review to deselect collections that have not been exported.

Imported mechanical values, SI units, frequency-dependent layers, TSV source paths
and the selected export folder are retained with import provenance. Missing fit
values remain missing. Vendor files are not modified. Unknown diagnostic columns
remain in the original TSV and are not automatically exposed as analysis channels.

Numeric parameters use SI units: spring constant N/m, sensitivity m/V, tip radius
metres, force newtons, height metres, time seconds, modulus pascals. Cone angles
and phase offsets use degrees. Fractional ranges refer to sample order; absolute
elasticity/baseline ranges refer to height and other absolute ranges to time.
Probe geometry is a scientific input, not inferred from the tissue name.

### Preview Key Points

The **Key points** toggle shows numbered markers and an SI-unit legend derived
from the actual full-resolution processing samples, even when the plotted trace
is decimated. Baseline views include the selected range, fitted tilt, a range
close-up and the corrected zero-force reference. Contact detection shows the
detected sample, noise window and threshold. Elasticity distinguishes detected
contact from jointly fitted contact and marks the applied fit range. Retract
adhesion marks the force minimum, tail reference, reference window and magnitude.
Pause response plots mark the fit interval and time constant when it falls within
the recorded interval; held-channel traces do not show response-fit markers.
Modulation plots mark the fitted sweep interval.

Residual plots retain interval markers but hide force/contact references because
they use a different vertical coordinate. Hiding key points does not change plot
bounds. These annotations do not change recipes, fit methods or saved results;
older records without annotation metadata remain viewable.

## Scientific Status

The default native 1.1 engine uses linear baseline correction, a baseline-noise contact
threshold, fixed-contact Hertz/Sneddon fits for sphere/cone/flat tips, single
exponential pause fits, sinusoidal modulation fits with polynomial trends, and
retract adhesion. These are MechScape methods, not a certified reproduction of
JPK Data Processing.

JPK template import preserves original properties, segment ordinals, ranges, and
per-operation geometries. Imported JPK execution is deliberately blocked until
numerical equivalence is certified. In particular, the supplied template contains
triangular/quadratic pyramids, vendor contact-point behavior and smoothed channels
that are not yet implemented and validated. Resetting to the native preset creates
a different scientific recipe; it does not convert the JPK method into an equivalent
one. Native golden fixtures verify analytical modulus, modulation amplitude/phase,
and the separate pause-response time constants.
The paired-table comparison utility retains duplicate headers and checks 1% scalar
agreement, 1 degree phase agreement, signs and missingness; it does not by itself
certify the engine.

### Pause Control Modes

The native 1.1 preset separates the two acquisition controls:

- **Constant-force creep:** select pauses identified as constant-force/feedback-on
  by the acquisition protocol and fit measured height versus time (metres).
- **Constant-height relaxation:** select constant-height pauses and fit calibrated,
  baseline-corrected force versus time (newtons).

Each branch fits `baseline + amplitude * exp(-t / tau)` independently of contact
detection. Preview shows the response, fitted trace, residuals, and held channel;
records include the acquisition segment ID, control mode, units, time constant,
and held-channel span. Selection follows metadata, not the order of the pauses.
The protocol table exposes both controls. Environment feedback settings alone do
not identify a pause's actual control mode.

Unknown or conflicting metadata blocks mode-specific fits by default. An explicit
single-pause override is available in the inspector and recorded as a recipe
override. Saved 1.0 recipes retain their original channels and fingerprints; choose
the new native preset to create a separate corrected version.

These are phenomenological response fits: measured piezo height is not indentation,
and a constant-height hold does not guarantee constant indentation. The reported
time constants are not automatically converted into material viscosity or creep
compliance. Native height fitting does not reproduce the JPK template's smoothing.

### Selectable Pause Models

Each creep or relaxation step has an independent **Fit model** selector. The
default remains single-exponential. Selecting an additional model upgrades the
working recipe to **1.3.0** without resetting calibration, ranges or other steps.
Saved 1.0, 1.1 and 1.2 recipes, fingerprints and numerical results are unchanged.
Imported JPK recipes remain execution-gated and their model control is disabled.

All equations use elapsed time from the first selected pause sample and a fitted
offset `B`; amplitudes have the response's units (m for height, N for force):

- **Single exponential:** `B + A exp(-t/tau)`. Existing fixed/profiled methods and
  their original settings remain available.
- **Double exponential:** `B + A_fast exp(-t/tau_fast) + A_slow exp(-t/tau_slow)`.
  Results are canonically ordered by time constant; both in-window times are
  marked in Preview. No arbitrary single time constant is reported.
- **Stretched exponential (KWW):** `B + A exp(-(t/tau)^beta)`, with
  `0 < beta <= 1`. The characteristic time is marked at `B + A/e`.
- **Regularized power law:** `B + A (1 + t/t_ref)^(-alpha)`, with `alpha > 0`.
  `t_ref` is fixed, not fitted, and defaults to the median selected sampling
  interval. Its resolved value is recorded; this regularizes the origin and is
  not an unshifted power law. No exponential time constant is inferred.

Advanced limits expose time-constant bounds for exponential models, beta/alpha
bounds and the power-law time reference. Automatic time limits are one tenth of
the minimum sampling interval and 100 times the selected duration (at least
1 microsecond). An amplitude-sign option applies to all amplitudes; opposing
double-exponential signs are flagged even when allowed.

New fits require at least 25 finite samples and increasing time. Deterministic
multi-start, scaled, bounded SciPy least squares preserves the full-resolution
samples. Reliability checks are mandatory: rank/parameter uncertainty, bound
proximity, response/residual ratio and poorly separated double-exponential times
produce **Review required**, not an automatic optimizer failure or silent
fallback to a different model. Fit limits, method version, units, selected time
origin, parameters and warnings are retained in preview/batch records. Residual
RMS, R-squared and normalized AICc are reported. AICc uses the shared response
normalization and includes estimated residual variance; comparisons require the
same curve, response and selected samples. Local IID-residual errors are not
biological uncertainty estimates. There is no automatic model selection.

These are empirical response models, not automatic conversions to viscosity,
compliance or material modulus. Single/double exponential and power-law AFM pause
fits are discussed in this [AFM stress-relaxation methods article](https://pmc.ncbi.nlm.nih.gov/articles/PMC9796732/);
the KWW force-response form follows [Okajima et al.](https://eprints.lib.hokudai.ac.jp/dspace/bitstream/2115/45745/3/JJAP46_5552-5555.pdf).
The numerical implementation uses [SciPy bounded least squares](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html).
These references do not certify equivalence to JPK or validate material assumptions
for the supplied tissue datasets.

Run `PYTHONPATH=. python _validation/validate_pause_models.py` for separate,
read-only previews of first/middle/last acquired curves from the representative
Kidney and Lung acquisitions. Reports are saved in
`_validation/preprocessing/pause-models/`; source inputs and the original active
run are hash-checked. No batch is activated by this validation.

## Storage And Recovery

Recipes, source hashes, runtime versions and per-curve records are stored under
`data.mscape.zarr/preprocessing/` (or the equivalent existing project store).
Managed curves retain calibrated time, height and deflection traces in ZIP-backed
Zarr shards with concatenated arrays, offsets and site indexes. This avoids small
file allocation amplification on external volumes. Other instrument channels are
not currently retained in normalized shards. Vendor acquisitions are never edited.
New shards retain pause control descriptors. When reprocessing older managed
shards from an available vendor acquisition, a hashed-source protocol sidecar
records those descriptors without rewriting the calibrated arrays. Unknown modes
remain unknown when the original acquisition metadata cannot be recovered.

Scientific failures are recorded per curve and independent branches retain their
results. Infrastructure failures stop a run while keeping completed checkpoints.
Unchanged cancelled/failed runs resume; retrying scientific failures creates a new
run and copies successful checkpoints. Grid positions with no acquired curve are
marked separately from curves that failed processing. Free-space checks run before
processing and between acquisitions; estimates are conservative, not a guarantee.

Activation preserves registered coordinates and annotations. Imported measurements
and raster metadata are retained for restoration; active mechanical raster values
are read from the activated table rather than overwriting source-derived rasters.
Pause fit parameters and diagnostics are available in saved run records and the
niche inspector; currently only elasticity, adhesion and primary dynamic moduli
are projected into Explorer channels.

Complete snapshots include managed raw curves and preprocessing records. Compact
snapshots include recipes, provenance and derived results, but omit raw curves.
Source-disconnected processing requires a complete managed import. Linked imports
still need the original acquisition files.

## Verification

Run backend tests with pytest and build the renderer with `npm run build` in
`mechscape-web`. `_validation/validate_preprocessing.py` imports Kidney_WTI_HQ into
a separate validation folder, checks all vendor file hashes before/after, and saves
preview, job and report JSON. The real dataset contains 326 acquisitions, 3,197
declared grid positions and 2,912 acquired curves. Native processing results are
validation output and must not be treated as JPK-equivalent biological conclusions.

`_validation/check_preprocessing_output.py` verifies source-disconnected curve
inspection, the real interrupted-map indexes (24 through 99), and complete/compact
snapshot reopen with identical derived values. It uses temporary snapshot files
and records the results in `_validation/preprocessing/reopen-report.json`.

`_validation/validate_pause_modes.py` tests the native 1.1 preset through REST
previews and managed batch execution on one real Kidney acquisition (76 curves)
and one Lung acquisition (49 curves). Both pause branches completed on all 125
curves, with identical live-source and normalized offline results for the checked
curves. Source hashes and the existing 1.0 run/recipe fingerprint remain unchanged.
The complete workflows still flag 54 curves for contact detection or insufficient
contact samples; successful pause fits do not imply a passed full-workflow QC.
The report is `_validation/preprocessing/pause-modes/report.json`.

Pass `--output /private/tmp/mechscape-pause-validation` to keep new curve caches
off a nearly full external volume. Browser validation also checks the two control
labels, response units, residuals, and held-channel switching in the Process panel.

### Kidney JPK Ground Truth

For a display-only regression check, run
`PYTHONPATH=. python _validation/validate_preview_annotations.py` after generating
the joint-fit validation reports below. It compares all nine stored Kidney
previews with newly annotated previews, excluding only plot metadata, and checks
all 889 vendor/reference hashes. Output is kept separately under
`_validation/preprocessing/preview-key-points/`.

`_validation/validate_kidney_ground_truth.py` compares the supplied 2026-10-02 JPK
batch against native 1.1 without writing to source data or activating project
results. Run it from the repository root:

```sh
PYTHONPATH=. python _validation/validate_kidney_ground_truth.py
```

The output directory can be changed with `--output`.

The reference covers 296 single-point acquisitions, not all 2,912 Kidney curves.
Each curve is matched by raw filename, curve index, position index and coordinates.
All 296 per-acquisition JPK recipes match the supplied processing template.
Duplicate pause/sweep column names remain distinct; modulation comparisons use
actual frequency, and missing results remain missing. Unitless JPK columns are
accepted only when their cells contain no finite value. The static unit-labelled
modulus takes precedence over the lowest-frequency dynamic fallback on import.

The native default completes 286/296 workflows but is **not JPK-equivalent**.
Median paired absolute relative errors are 37.42% for static modulus, 0.0215% for
constant-force time constant, 0.174% for constant-height time constant and 86.67%
for adhesion. At 10 Hz the median phase-delta error is 0.337 degrees. These medians
exclude missing pairs; coverage and agreement rates are reported separately.

The JPK template specifies a 5 um spherical probe; the native default uses 10 um.
A separate radius-only diagnostic reduces the 10 Hz dynamic-modulus median error
from 31.67% to 5.05%, while static-modulus error remains 28.52%. It does not reproduce
JPK's baseline range, smoothed height, joint contact/baseline fit or adhesion method.
Native pause fits also differ in time-constant bounds. JPK's `accept-increase=false`
flag cannot be interpreted as a nonnegative-amplitude constraint: 30 supplied
relaxation amplitudes are negative. Vendor flag and percentage-range semantics
require validation before they can be mapped to native parameters.
Fifteen relaxation fits are marked successful near the native upper bound (about
100 s). Fourteen have no JPK relaxation result; the remaining reference is 0.0591 s.
Fit completion alone is not a reliability check. Six authenticated import-wizard
previews reproduce batch metrics and verify both pause controls and response units.

Reports, recipe fingerprints, hashes of all 889 inputs, paired CSVs, workflow
failures, largest discrepancies and plots are saved under
`_validation/preprocessing/kidney-jpk-ground-truth/`. Before using native results as
a replacement for this JPK workflow, validate joint contact fitting, baseline/range
conventions, smoothing and pause-fit identifiability in a new immutable engine
version. The imported-JPK execution gate remains in place.

### Opt-In Joint Fit And Reliability Checks

Choose **Joint fit + QC · 1.2** in the native workflow preset selector to create a
new recipe. The default remains **Fixed contact · 1.1**. Existing 1.0/1.1 recipes,
fingerprints, numerical methods and saved results are retained unchanged.

The joint elasticity stage fits modulus, tip contact position and a constant force
baseline together with bounded SciPy least squares. It uses the existing sphere,
cone or flat-tip contact model and calibrated tip position (height + deflection).
The fitted contact is propagated to modulation. The node inspector exposes probe
geometry, fit range, minimum contact samples, modulus limits and reliability
thresholds. It does not implement JPK's smoothing or vendor range conventions.

Pause fitting uses a deterministic time-constant profile search with linear
baseline/amplitude fits, followed by bounded refinement. Both pause controls keep
their own response channels and SI units. Reliability checks flag parameter bounds,
low signal relative to residuals and poorly identified modulus or time constant.
Standard errors describe a local model with independent, equal-variance residuals;
they are not biological confidence intervals. Native amplitude-sign constraints
are explicit and must not be inferred from an undocumented JPK flag.

Previews retain flagged traces and parameters and show **Review required**.
Batch records distinguish accepted, review-required and failed curves. A flagged
joint contact blocks dependent modulation; activation withholds rejected static
fits and clears missing/rejected dynamic values for the processed niches, so
previously imported measurements cannot masquerade as new fit results. Original
imported values remain restorable and no batch is activated automatically.

Validate this candidate against the same Kidney ground truth:

```sh
PYTHONPATH=. python _validation/validate_kidney_ground_truth.py --include-joint
```

With the JPK probe radius matched to 5 um, static-modulus median absolute relative
error decreases from 28.52% (fixed 1.1) to 2.76% (joint 1.2), with 288/290 finite
reference results paired. The extreme relaxation fit changes from approximately
100 s to 0.06045 s versus the JPK value of 0.05911 s. Across 296 curves, the candidate
has 271 accepted, 12 review-required and 13 failed workflows. Completed optimization
is not equivalent to passing scientific QC.

The 10 Hz dynamic-modulus median error increases from 5.05% to 6.38%; adhesion
remains different. This candidate is **not JPK-equivalent** and remains opt-in.
Baseline/range conventions, smoothing and the modulation reference require further
validation. Reports and recipes are saved separately under
`_validation/preprocessing/kidney-jpk-joint-1.2/`, with all 889 source hashes unchanged.
