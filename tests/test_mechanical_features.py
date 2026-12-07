"""Parameter publication preserves scientific values, lineage, and eligibility."""

import json
import os
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from anndata import AnnData

from mechscape.application.analysis_inputs import prepare_inputs
from mechscape.application.processing.curve_workflow import atomic_json
from mechscape.application.processing.features import (activate_set, feature_detail, feature_summary, load_set,
    parameter_table, preview_features, project_revision, publish_set)
from mechscape.models.recipes import native_recipe
from mechscape.models.project import AnalysisRequest, FeatureQuery, SelectionGroup

RUN = "abcdef0123456789"


def fixture_store(tmp_path, model="double_exponential"):
    ids = [f"n{i}" for i in range(6)]
    table = AnnData(np.arange(6, dtype=float)[:, None] + 100,
        obs=pd.DataFrame({"niche_id": ids, "acquisition_id": ["a"] * 6, "curve_index": range(6),
                          "collection_id": ["collection"] * 6}, index=ids),
        var=pd.DataFrame({"quantity": ["Imported modulus"], "unit": ["Pa"]}, index=["young_modulus"]),
        obsm={"spatial": np.column_stack([np.arange(6), np.zeros(6)])})
    store = SimpleNamespace(path=tmp_path / "sample.mscape.zarr", sdata=SimpleNamespace(tables={"mech": table}), manifest={})
    recipe = native_recipe("1.3.0")
    node = next(node for node in recipe.nodes if node.id == "creep")
    if model != "single_exponential":
        node.parameters["fit_model"] = model
    directory = store.path / "preprocessing/runs" / RUN
    atomic_json(directory / "run.json", {"id": RUN, "status": "done", "recipe": recipe.model_dump(), "sources": []})
    for i in range(5):
        response = {"fit_model": model, "control_mode": "constant_force", "response_channel": "height", "unit": "m",
                    "baseline": 1e-6, "amplitude": -i * 1e-8, "residual_rms": 1e-10,
                    "fit_valid": i < 3, "fit_warnings": [] if i < 3 else ["Not identifiable"]}
        if model == "double_exponential":
            response.update(tau_fast_s=.1 + i, tau_slow_s=5. + i, amplitude_fast=-1e-8, amplitude_slow=-2e-8)
        elif model == "stretched_exponential":
            response.update(time_constant_s=.1 + i, beta=.7)
        elif model == "power_law":
            response.update(alpha=.2 + i, power_time_reference_s=.001)
        else:
            response.update(decay_time_s=.1 + i, time_constant_s=.1 + i)
        atomic_json(directory / f"curves/a-{i}.json", {"acquisition_id": "a", "curve_index": i, "status": "failed",
            "nodes": [{"node_id": "creep", "status": "done", "metrics": {"pause_4": response}},
                      {"node_id": "adhesion", "status": "done", "metrics": {"adhesion": i * 1e-9}},
                      {"node_id": "elasticity", "status": "failed", "metrics": {}, "error": "Contact failed"}]})
    return store


def reference(record, feature):
    return {"feature_set_id": record["id"], "feature_set_hash": record["content_hash"], "feature_id": feature["id"]}


@pytest.mark.parametrize("model,metric", [("single_exponential", "time_constant_s"), ("double_exponential", "tau_fast_s"),
    ("stretched_exponential", "time_constant_s"), ("power_law", "alpha")])
def test_model_specific_publication_and_exact_values(tmp_path, model, metric):
    store = fixture_store(tmp_path, model)
    original = store.sdata.tables["mech"].copy()
    preview = preview_features(store, RUN)
    record = publish_set(store, RUN, expected_revision=preview["revision"], preview_hash=preview["content_hash"])
    feature = next(item for item in record["features"] if item["family"] == "Creep" and item["metric"] == metric)
    detail = feature_detail(store, "n1", feature["id"])
    assert detail["value"] == (1.2 if model == "power_law" else 1.1)
    assert detail["quality"] == "accepted"
    assert detail["origin"]["metric_key"] == "pause_4"
    assert detail["origin"]["curve_index"] == 1
    assert feature["coverage"]["accepted"] == 3
    assert feature["coverage"]["review_required"] == 2
    assert feature["coverage"]["not_applicable"] == 1
    if model == "power_law":
        assert not any(".tau" in item["quantity_id"] for item in record["features"] if item["family"] == "Creep")
    resolved = parameter_table(store)
    assert resolved.n_vars > original.n_vars
    np.testing.assert_array_equal(store.sdata.tables["mech"].X, original.X)
    np.testing.assert_array_equal(resolved.obsm["spatial"], original.obsm["spatial"])
    restored = activate_set(store, None, project_revision(store))
    assert restored["active_set_id"] is None
    assert parameter_table(store) is store.sdata.tables["mech"]
    assert load_set(store, record["id"])[0]["content_hash"] == record["content_hash"]


def test_quality_is_per_branch_and_legacy_is_not_accepted(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    adhesion = next(item for item in record["features"] if item["metric"] == "adhesion")
    assert adhesion["coverage"]["not_assessed"] == 5
    assert adhesion["coverage"]["accepted"] == 0
    assert feature_detail(store, "n3", adhesion["id"])["value"] == pytest.approx(3e-9)
    fast = next(item for item in record["features"] if item["metric"] == "tau_fast_s")
    summary = feature_summary(store, FeatureQuery(feature_refs=[reference(record, fast)], quality=["accepted"]))
    assert summary["total"] == 6
    assert summary["features"][0]["n"] == 3
    assert summary["features"][0]["median"] == 1.1


def test_reordered_geometry_joins_by_niche_id(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    fast = next(item for item in record["features"] if item["metric"] == "tau_fast_s")
    store.sdata.tables["mech"] = store.sdata.tables["mech"][[2, 0, 1]].copy()
    table = parameter_table(store)
    np.testing.assert_array_equal(table[:, fast["id"]].X[:, 0], [2.1, .1, 1.1])


def test_cancelled_or_stale_publication_never_changes_active_set(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    revision = project_revision(store)
    with pytest.raises(InterruptedError):
        publish_set(store, RUN, cancelled=lambda: True)
    with pytest.raises(ValueError, match="Project changed"):
        publish_set(store, RUN, expected_revision="stale")
    assert load_set(store)[0]["id"] == record["id"]
    assert project_revision(store) == revision
    assert not list((store.path / "preprocessing/features").glob(".staging-*"))


def test_corrupt_feature_metadata_is_rejected(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    path = store.path / "preprocessing/features" / record["id"] / "set.json"
    timestamp_ns = path.stat().st_mtime_ns // 2_000_000_000 * 2_000_000_000
    os.utime(path, ns=(timestamp_ns, timestamp_ns))
    load_set(store)
    metadata = json.loads(path.read_text())
    metadata["features"][0]["unit"] = "wrong"
    atomic_json(path, metadata)
    os.utime(path, ns=(timestamp_ns, timestamp_ns))
    with pytest.raises(ValueError, match="hash is corrupt"):
        load_set(store)


def test_pinned_analysis_honors_exclusions_selection_and_quality(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    fast = next(item for item in record["features"] if item["metric"] == "tau_fast_s")
    request = AnalysisRequest(kind="pca", feature_refs=[reference(record, fast)], quality=["accepted", "review_required"],
        site_ids=["n0", "n1", "n2", "n3"], missing_policy="complete_cases", params={"collection_ids": ["collection"]})
    groups = [SelectionGroup(name="Rejected", niche_ids=["n1"], excluded=True)]
    table, frozen, _, snapshot = prepare_inputs(store, request, groups)
    assert table.obs["niche_id"].tolist() == ["n0", "n2", "n3"]
    assert snapshot["n_excluded"] == 1
    assert snapshot["n_included"] == 3
    np.testing.assert_array_equal(table.X[:, 0], [.1, 2.1, 3.1])
    activate_set(store, None)
    store.sdata.tables["mech"].obsm["spatial"][:] = 999
    assert table.obsm["spatial"][0, 0] == 0
    assert frozen.channels == [fast["id"]]


def test_stale_preview_and_unassessed_inputs_are_blocked(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    adhesion = next(item for item in record["features"] if item["metric"] == "adhesion")
    request = AnalysisRequest(kind="pca", feature_refs=[reference(record, adhesion)], missing_policy="complete_cases")
    with pytest.raises(ValueError, match="No eligible"):
        prepare_inputs(store, request, [])
    request.quality = ["not_assessed"]
    request.preview_hash = "stale"
    with pytest.raises(ValueError, match="inputs changed"):
        prepare_inputs(store, request, [])


def test_pause_control_unit_conflicts_cannot_be_published(tmp_path):
    store = fixture_store(tmp_path)
    path = store.path / "preprocessing/runs" / RUN / "curves/a-0.json"
    result = json.loads(path.read_text())
    result["nodes"][0]["metrics"]["pause_4"]["unit"] = "N"
    atomic_json(path, result)
    with pytest.raises(ValueError, match="unit conflicts"):
        publish_set(store, RUN)
