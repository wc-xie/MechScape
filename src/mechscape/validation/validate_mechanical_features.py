"""Replay saved real fits into isolated stores, without fitting or source writes.

Run from the mechscape package directory with the scientific Python environment.
"""

import argparse
import hashlib
import json
import shutil
from copy import deepcopy
from pathlib import Path

import anndata
import numpy as np
import zarr

from mechscape.application.analysis_inputs import prepare_inputs
from mechscape.io.store import MechStore
from mechscape.application.processing.curve_workflow import atomic_json
from mechscape.application.processing.features import feature_detail, publish_set, parameter_table, load_set
from mechscape.models.project import AnalysisRequest

ROOT = Path(__file__).resolve().parents[2]
VALIDATION = ROOT / "_validation/preprocessing"
SOURCE = VALIDATION / "Kidney_WTI_HQ/Kidney_preprocessing.mscape.zarr"
OUTPUT = Path("/private/tmp/mechscape-mechanical-feature-validation-v3")
REPORT = VALIDATION / "mechanical-features/report.json"
RUN = "db6271c9fab946a7"


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_store(name, table, metadata, output):
    store = MechStore.create(output / f"{name}.mscape.zarr", name)
    copied = table.copy()
    copied.uns.pop("spatialdata_attrs", None)
    store.put_table(copied)
    for key in ("scan_catalog", "stage_um", "_import_source"):
        if key in metadata:
            store.manifest[key] = deepcopy(metadata[key])
    store.persist_attrs()
    return store


def main(output=OUTPUT, report=REPORT):
    if output.exists():
        raise FileExistsError(f"Validation output exists: {output}. Use --output with a fresh path.")
    metadata = json.loads((SOURCE / ".zattrs").read_text())["mechscape"]
    table = anndata.read_zarr(SOURCE / "tables/mech")
    previews = sorted((VALIDATION / "pause-models/previews").glob("*.json"))
    run_source = SOURCE / "preprocessing/runs" / RUN
    protected = [SOURCE / ".zattrs", run_source / "run.json", *run_source.glob("curves/[!._]*.json"), *previews]
    protected += [ROOT / "omics_data/mechanomics/By-Tissue" / sample / filename for sample, filename in [
        ("Kidney_WTI_HQ", "map-data-2026.09.29-18.11.54.469.jpk-force-map"),
        ("Lung-HQ", "map-data-2026.09.29-19.12.39.950.jpk-force-map")]]
    before = {str(path): sha(path) for path in protected}
    full = make_store("Kidney_saved_workflow", table, metadata, output)
    shutil.copytree(run_source, full.path / "preprocessing/runs" / RUN,
                    ignore=shutil.ignore_patterns("._*"))
    full.manifest["active_preprocess_run"] = RUN
    full.persist_attrs()
    tissue = zarr.open_group(str(SOURCE / "images/tissue"), mode="r")["4"][:]
    frame = metadata["stage_um"]
    full.put_image(np.moveaxis(tissue, 0, -1), um_per_pixel=frame["um_per_pixel"] * 16,
                   origin_x_um=frame["origin_x_um"], origin_y_um=frame["origin_y_um"])
    full.manifest["stage_um"]["um_per_pixel"] *= 16
    full.persist_attrs()
    record = publish_set(full, RUN, name="Saved workflow 1.1 (full grid)")
    checks = 0
    for path in run_source.glob("curves/[!._]*.json"):
        result = json.loads(path.read_text())
        matches = table.obs.loc[(table.obs.acquisition_id.astype(str) == result["acquisition_id"]) &
                                (table.obs.curve_index.astype(int) == result["curve_index"]), "niche_id"]
        if not len(matches):
            continue
        for feature in record["features"]:
            exact = feature_detail(full, str(matches.iloc[0]), feature["id"])
            expected = exact["metrics"].get(feature["metric"])
            if isinstance(expected, (float, int)) and np.isfinite(expected):
                assert exact["value"] == expected
                checks += 1
    assert checks > 1000
    full_record = {"store": str(full.path), "set_id": record["id"], "n_sites": table.n_obs,
                   "exact_scalar_checks": checks, "coverage": {f["id"]: f["coverage"] for f in record["features"]}}
    model_records = []
    for sample, acquisition in [("Kidney_WTI_HQ", "scan_20260929T181154469"), ("Lung-HQ", "scan_20260929T191239950")]:
        subset = table[table.obs.acquisition_id.astype(str) == acquisition].copy()
        assert subset.n_obs > 0
        store = make_store(f"{sample}_pause_models", subset, metadata, output)
        catalog = store.manifest["scan_catalog"]
        catalog["acquisitions"] = [a for a in catalog["acquisitions"] if a["id"] == acquisition]
        catalog["collections"] = [c for c in catalog["collections"] if c["id"] in set(subset.obs.collection_id.astype(str))]
        store.persist_attrs()
        models = ["single_exponential", "double_exponential", "stretched_exponential", "power_law"]
        for model in models:
            selected = [json.loads(path.read_text()) for path in previews if path.name.startswith(sample + "-") and path.name.endswith("-" + model + ".json")]
            run_id = hashlib.sha256(f"{sample}/{model}".encode()).hexdigest()[:16]
            directory = store.path / "preprocessing/runs" / run_id
            atomic_json(directory / "run.json", {"id": run_id, "status": "done", "recipe": selected[0]["recipe"], "sources": []})
            for saved in selected:
                result = saved["result"]
                result.update(acquisition_id=acquisition, source_file=saved["source"])
                atomic_json(directory / f"curves/{acquisition}-{result['curve_index']}.json", result)
            published = publish_set(store, run_id, name=f"{sample} / {model}")
            for saved in selected:
                result = saved["result"]
                site = subset.obs.loc[subset.obs.curve_index.astype(int) == result["curve_index"], "niche_id"].iloc[0]
                for feature in published["features"]:
                    if feature["family"] not in {"Creep", "Relaxation"}:
                        continue
                    exact = feature_detail(store, str(site), feature["id"])
                    expected = exact["metrics"].get(feature["metric"])
                    if isinstance(expected, (float, int)) and np.isfinite(expected):
                        assert exact["value"] == expected
            primary = next(f for f in published["features"] if f["family"] == "Creep" and (f["metric"].startswith("tau") or f["metric"] in {"time_constant_s", "alpha"}))
            request = AnalysisRequest(kind="pca", feature_refs=[{"feature_set_id": published["id"], "feature_set_hash": published["content_hash"], "feature_id": primary["id"]}], missing_policy="complete_cases", quality=["accepted", "review_required"], params={"collection_ids": [str(subset.obs.collection_id.iloc[0])]})
            try:
                resolved, _, _, preview = prepare_inputs(store, request, [])
                assert resolved.n_obs == 3
            except ValueError as exc:
                if "Constant parameters" not in str(exc):
                    raise
                preview = {"blocked": str(exc), "reason": "The saved real fits have identical boundary-valued exponents"}
            np.testing.assert_array_equal(parameter_table(store).obsm["spatial"], subset.obsm["spatial"])
            reopened = MechStore.open(store.path)
            assert load_set(reopened)[0]["content_hash"] == published["content_hash"]
            model_records.append({"sample": sample, "model": model, "store": str(store.path), "run_id": run_id, "set_id": published["id"], "preview": preview})
    assert {str(path): sha(path) for path in protected} == before
    atomic_json(report, {"full_saved_workflow": full_record, "model_sets": model_records,
                        "protected_file_count": len(before), "source_unchanged": True,
                        "new_optimizations": 0, "test_scope": "Data integration, not new JPK scientific equivalence or independent-sample inference"})
    print(json.dumps({"report": str(report), "exact_scalar_checks": checks, "model_sets": len(model_records), "source_unchanged": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Fresh directory for isolated validation projects")
    parser.add_argument("--report", type=Path, default=REPORT, help="JSON report destination")
    args = parser.parse_args()
    main(args.output, args.report)
