# Force-Curve QC

Implemented on 2026-10-03 in Explore and Process. QC removes points from the
eligible population by recording reversible exclusion groups. It never deletes
raw curves, acquisition positions, imported values, or published fit parameters.

## Outlier Review

Choose a published parameter set or legacy channel, a collection, and either the
whole collection or a frozen selection population. Preview before committing.

- MAD: median +/- multiplier times normal-consistent MAD; default multiplier 3.5.
- IQR: Q1/Q3 +/- multiplier times IQR; default multiplier 1.5.
- Manual range: either or both bounds, in the displayed channel's native unit.
- Fit status: failed or review-required branch records, including missing values.
- MAD/IQR support low, high, or both tails. Missing values are reported separately.
- Zero spread produces no automatic exclusions; use explicit bounds or review.
- Review checkboxes can remove individual candidates from the proposed exclusion.

These are review heuristics, not hypothesis tests or an assurance that an unusual
measurement is invalid. Normal-consistent MAD uses SciPy's documented
[median absolute deviation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.median_abs_deviation.html).

## Advanced PCA

Select up to 32 measurements, diagnostics, or acquisition-context parameters from
one pinned set. Historical diagnostic-inclusive sets can be reviewed without
activating them. Median/IQR scaling is the default; mean/standard-deviation scaling
is available. This uses scikit-learn's
[RobustScaler](https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.RobustScaler.html)
and [PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html)
with deterministic full SVD and two components.

Choose median imputation or complete cases. Constant columns and columns with
fewer than three finite values are omitted and reported. Entirely unmeasured
points are never projected into an artificial median cluster; they have a
separate selection action and retain their values, quality flags, and curve links.
Partial imputation affects only the exploratory matrix, not scientific values.

The plot supports click, rectangle, lasso, pan, zoom, and fit. Shift adds,
Option/Alt subtracts, and Escape cancels an active gesture. Keyboard Enter/Space
selects focused points, including modifier combinations. Selections are linked
to the spatial view and results population. A review row opens the producing
parameter-set record and raw curves, not an unrelated active fit.

Assign a reason: statistical outlier, poor fit, glass/background, no contact, or
Other with a mandatory note. PCA separation, high modulus, or missing values
alone do not establish any of these biological/acquisition labels. Review the
raw curve, fit residuals, contact detection and spatial/image context. Old fits
remain not-assessed unless the producing workflow assessed them.

## Persistence And Recovery

Committing revalidates the preview hash and point membership. Stale previews,
read-only snapshots, and commits during project jobs are rejected. Decisions
save pinned parameter references, IDs, review notes, library versions, raw input
values/coordinates, thresholds, scaling/imputation, PCA scores and loadings under
`preprocessing/qc-reviews/<id>/`. Groups and view autosave share a project lock.

Saved decisions offer Restore and Re-exclude. Restoration keeps the immutable
decision evidence. Overlapping active exclusion groups use the union of their
IDs; restoring one group does not override another active exclusion.

Explore points/scan rasters, feature summaries, paged observations, new guided
analyses, new interpolation, cohort medians, and default table exports omit QC
exclusions. Existing analysis/interpolation artifacts retain their frozen inputs;
they are not rewritten. Full/compact snapshots preserve data and QC evidence.
Individual excluded niches and raw curves remain inspectable. Observation and
table-export APIs accept `include_excluded=true`; full table exports then include
a `qc_excluded` column.

Previews are bounded to 50,000 points and 32 parameters. Closing a preview ignores
its late response; this is not a background scientific job with persisted
cancellation/resume. Third-party classification and automatic glass/no-contact
prediction are not implemented.

## Verification

The backend suite passes 235 tests, with 18 skipped. The QC tests cover thresholds,
tails, zero spread, nonfinite values, PCA determinism, imputation, population
limits, branch status, stale inputs, invalid selections, restoration, read-only
behavior, raster/interpolation/analysis/cohort/export filtering, immutable values,
and snapshot evidence. TypeScript and the production renderer build pass; the
existing large-bundle warning remains.

Browser validation used only the isolated Kidney replay:

- 2,900-position collection; 2,570 finite creep times, 330 nonfinite.
- MAD flagged 46 candidates. Exclusion changed Explore to 2,854; restore returned
  it to 2,900. A frozen 46-point population stayed fixed after selecting five
  values above a manual bound of 10 seconds.
- Eight-channel PCA: 2,615 projected, 285 unprojected; 488 values imputed. These
  counts describe saved workflow coverage, not a diagnosis of absent contact.
- Rectangle selection, keyboard add/subtract, per-row review and historical-source
  inspection were exercised. Four test decisions covered all named reasons and
  were restored. Raw curves remained accessible, including both pause modes.
- A read-only replay verified 72,500 frozen scalar entries and matching coordinates
  across four decisions, identical to resolved source values; all preview hashes
  and saved PCA scores reproduced exactly. The 3,197-position imported matrix and
  geometry matched the source, and 2,913 saved fit files matched byte for byte.
  During that replay, 2,916 protected source files remained unchanged. No new fits
  or optimizations ran.

Report: `../../_validation/preprocessing/mechanical-features/qc-report.json`.
Repeat with `python -m mechscape.validation.validate_force_qc` from the repository
root, after restoring all test exclusions. Screenshots are alongside the report.

Desktop 1,440 x 900 and default 626 x 752 layouts were checked. Full accessibility,
50,000-point renderer performance, automated lasso gesture coverage, and signed
macOS/Windows desktop validation remain unverified.
