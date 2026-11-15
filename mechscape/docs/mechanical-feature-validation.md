# Mechanical Feature Validation

Validated on 2026-10-03 using the local scientific environment and browser client.

## Automated Checks

- Backend: 220 passed, 18 skipped, 31 dependency/data-model warnings.
- Renderer: TypeScript and Vite production build passed. The existing large
  JavaScript chunk warning remains; this is not a large-data performance gate.
- New tests cover four pause model definitions, units, independent branch QC,
  missing/not-applicable values, ID joins after reordered rows, unchanged geometry,
  cancellation, stale publication, corrupted metadata and analysis input freezing.
- API tests cover publication jobs, reversible activation, exact queries,
  complete-population CSV versus paged preview, analysis input persistence and
  compact snapshot reopen with dependency references intact.

## Saved Real Data Replay

`validation/validate_mechanical_features.py` reads the saved Kidney workflow 1.1
and existing Kidney/Lung pause previews into separate temporary projects.

- Full replay: 3,197 positions and 114,488 exact scalar comparisons.
- Eight model sets: single, double and stretched exponential, and power law for
  each tissue example. Both constant-force and constant-height pause outputs are
  distinguished; power-law fits do not acquire an invented time constant.
- 2,964 protected files hashed before and after replay: unchanged.
- New optimizations: zero. This verifies data integration, not new agreement with
  manually processed JPK ground truth or independent-sample statistical inference.

Report: `../../_validation/preprocessing/mechanical-features/report.json`.
To repeat without replacing the existing temporary projects:

```sh
NUMBA_CACHE_DIR=/private/tmp/mechscape-numba-cache MPLCONFIGDIR=/private/tmp/mechscape-matplotlib python validation/validate_mechanical_features.py --output /private/tmp/mechscape-features-new-run --report /private/tmp/mechscape-features-new-report.json
```

## Browser Checks

Used only the isolated `Kidney_saved_workflow` project, not the source project.

- Reviewed and published selected saved outputs through Process; activation
  returned to Explore and the active parameter set appeared in its selector.
- Creep summary/distribution resolved all 2,570 finite values in the 2,900-position
  collection, with explicit missingness and not-assessed quality for old records.
- Keyboard histogram selection returned five outlying niches; Table contained
  exactly the same five IDs. A row opened its value, run, pause metric and curve.
- Published inspection locked raw curves to the producing niche; no fitted trace
  was silently regenerated and the unrelated legacy re-fit control was disabled.
- Accepted-only analysis correctly blocked unassessed records until explicitly
  included. Two-channel PCA completed with 2,570 frozen niches, 330 removed for
  missingness, and input hash prefix `a8a5f5c7b67f`.
- After publishing another active set, the previous PCA retained its pinned
  population/hash and showed its historical parameter-set context.
- Desktop 1,440 x 960 and compact 900 x 800 views checked. Selected-niche details
  remain available as a closable compact overlay. Full accessibility and mobile
  regression testing are not claimed.
- The default 626 x 752 in-app view was also checked for wrapped drawer sizing,
  horizontally accessible canvas controls and parameter summaries.
- CSV button produced HTTP 200; API tests verify content. The in-app browser's
  final download destination was not independently verified.

Screenshots: `browser-review.png` and `browser-pca.png` in the report directory.
