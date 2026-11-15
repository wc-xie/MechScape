"""Read-only verification of browser QC evidence on the isolated Kidney replay."""

import argparse
import json
from pathlib import Path

import anndata
import numpy as np

from mechscape.application.force_qc import preview_qc
from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace
from mechscape.application.processing.curve_workflow import atomic_json
from mechscape.application.processing.features import load_set, query_features
from mechscape.models.project import FeatureQuery, ForceQcRequest
from mechscape.validation.validate_mechanical_features import ROOT, SOURCE, RUN, sha


def validate(project, report):
    source_run = SOURCE / "preprocessing/runs" / RUN
    protected = [SOURCE / ".zattrs", *source_run.rglob("[!._]*.json")]
    protected += [ROOT / "omics_data/mechanomics/By-Tissue/Kidney_WTI_HQ/map-data-2026.09.29-18.11.54.469.jpk-force-map",
                  ROOT / "omics_data/mechanomics/By-Tissue/Lung-HQ/map-data-2026.09.29-19.12.39.950.jpk-force-map"]
    before = {str(path): sha(path) for path in protected}
    store = MechStore.open(project)
    document = load_workspace(project)
    assert document.qc_reviews, "Run the browser validation first"
    assert not any(group.excluded for group in document.groups), "Restore all test exclusions first"
    source = anndata.read_zarr(SOURCE / "tables/mech")
    copied = store.sdata.tables["mech"]
    np.testing.assert_array_equal(copied.X, source.X)
    np.testing.assert_array_equal(copied.obsm["spatial"], source.obsm["spatial"])
    np.testing.assert_array_equal(copied.obs.niche_id, source.obs.niche_id)
    run_copies = 0
    for path in source_run.rglob("[!._]*.json"):
        copy = store.path / "preprocessing/runs" / RUN / path.relative_to(source_run)
        assert sha(path) == sha(copy), f"Saved fitting record changed: {path.name}"
        run_copies += 1
    reviewed = []
    for review in document.qc_reviews:
        evidence = anndata.read_h5ad(store.path / review.input_path)
        saved = json.loads((store.path / review.input_path).with_name("preview.json").read_text())
        table, names, ids, mask, values, quality = query_features(store, review.request.query)
        np.testing.assert_array_equal(evidence.X, values[mask])
        np.testing.assert_array_equal(evidence.obs.niche_id, ids[mask])
        np.testing.assert_array_equal(evidence.obsm["spatial"], table.obsm["spatial"][mask])
        reproduced, _ = preview_qc(store, review.request, document.groups)
        assert reproduced["preview_hash"] == review.preview_hash == saved["preview_hash"]
        assert set(review.niche_ids) <= set(saved["reviewable_ids"])
        if review.request.mode == "pca":
            np.testing.assert_array_equal([p["values"] for p in reproduced["scores"]], [p["values"] for p in saved["scores"]])
        reviewed.append({"id": review.id, "classification": review.classification, "points": len(review.niche_ids),
                         "mode": review.request.mode, "preview_hash": review.preview_hash,
                         "frozen_value_checks": int(evidence.n_obs * evidence.n_vars), "restored": True})
    # Use the original diagnostic-inclusive set without activating it or re-fitting.
    records = [json.loads(path.read_text()) for path in (store.path / "preprocessing/features").glob("*/set.json")]
    record = next(item for item in records if item["name"] == "Saved workflow 1.1 (full grid)")
    load_set(store, record["id"])
    collection = next(item["id"] for item in store.manifest["scan_catalog"]["collections"] if item["n_pixels"] == 2900)
    creep = next(item for item in record["features"] if item["metric"] == "time_constant_s" and item["family"] == "Creep")
    request = ForceQcRequest(query=FeatureQuery(feature_refs=[{"feature_set_id": record["id"], "feature_set_hash": record["content_hash"], "feature_id": creep["id"]}], collection_id=collection))
    outliers, _ = preview_qc(store, request, document.groups)
    after = {str(path): sha(path) for path in protected}
    assert before == after
    result = {"project": str(project), "source": str(SOURCE), "n_sites": int(copied.n_obs),
              "reviewed_decisions": reviewed, "all_test_exclusions_restored": True,
              "saved_fit_files_equal_to_source": run_copies, "protected_source_files_unchanged_during_replay": len(protected),
              "outlier_population": outliers["population"], "mad_candidates": len(outliers["candidate_ids"]),
              "missing_creep_values": outliers["missing"], "new_optimizations": 0}
    atomic_json(report, result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=Path("/private/tmp/mechscape-mechanical-feature-validation-v3/Kidney_saved_workflow.mscape.zarr"))
    parser.add_argument("--report", type=Path, default=ROOT / "_validation/preprocessing/mechanical-features/qc-report.json")
    options = parser.parse_args()
    validate(options.project, options.report)
