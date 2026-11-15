"""QC is reproducible, reviewable, and never changes scientific measurements."""

import hashlib
import io
import shutil
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from anndata import AnnData, read_h5ad
from fastapi.testclient import TestClient
from PIL import Image

from mechscape.application.force_qc import preview_qc
from mechscape.application.analysis_inputs import prepare_inputs
from mechscape.io.snapshot import create_snapshot, extract_snapshot
from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.application.processing.features import QUALITY, feature_summary, publish_set
from mechscape.api.app import _key, create_app
from mechscape.models.project import AnalysisRequest, FeatureQuery, ForceQcRequest, SelectionGroup
from mechscape.application.legacy_state import scan_image_png
from .test_mechanical_features import RUN, fixture_store, reference


def numeric_store(tmp_path, matrix):
    matrix = np.asarray(matrix, dtype=float)
    if matrix.ndim == 1:
        matrix = matrix[:, None]
    ids = [f"n{i}" for i in range(len(matrix))]
    names = [f"v{i}" for i in range(matrix.shape[1])]
    table = AnnData(matrix, obs=pd.DataFrame({"niche_id": ids, "collection_id": "c"}, index=ids),
        var=pd.DataFrame({"quantity": names, "unit": "Pa"}, index=names),
        obsm={"spatial": np.column_stack([np.arange(len(ids)), np.zeros(len(ids))])})
    return SimpleNamespace(path=tmp_path / "numeric.mscape.zarr", sdata=SimpleNamespace(tables={"mech": table}), manifest={})


@pytest.mark.parametrize("method,tail,expected", [("mad", "both", ["n0", "n8"]), ("mad", "low", ["n0"]),
    ("mad", "high", ["n8"]), ("iqr", "both", ["n0", "n8"])])
def test_outlier_rules_and_tails(tmp_path, method, tail, expected):
    store = numeric_store(tmp_path, [-100, 8, 9, 10, 11, 12, 13, 14, 100, np.nan])
    request = ForceQcRequest(query=FeatureQuery(channels=["v0"]), method=method, tail=tail)
    result, frozen = preview_qc(store, request, [])
    assert result["candidate_ids"] == expected
    assert result["finite"] == 9 and result["missing"] == 1
    np.testing.assert_array_equal(frozen.X, store.sdata.tables["mech"].X)
    assert preview_qc(store, request, [])[0]["preview_hash"] == result["preview_hash"]


def test_constant_values_need_explicit_bounds(tmp_path):
    store = numeric_store(tmp_path, [10, 10, 10, 10, 10, 100])
    for method in ("mad", "iqr"):
        result, _ = preview_qc(store, ForceQcRequest(query=FeatureQuery(channels=["v0"]), method=method), [])
        assert not result["candidate_ids"] and "Zero spread" in result["warnings"][0]
    request = ForceQcRequest(query=FeatureQuery(channels=["v0"]), method="range", upper=10)
    assert preview_qc(store, request, [])[0]["candidate_ids"] == ["n5"]
    request.lower = 10
    with pytest.raises(ValueError, match="Lower bound"):
        preview_qc(store, request, [])


def test_qc_library_versions_fall_back_when_package_metadata_is_missing(tmp_path, monkeypatch):
    from importlib.metadata import PackageNotFoundError
    from mechscape.analysis import force_qc

    monkeypatch.setattr(force_qc, "version", lambda name: (_ for _ in ()).throw(PackageNotFoundError(name)))
    store = numeric_store(tmp_path, [1, 2, 3, 4, 5, 100])
    request = ForceQcRequest(query=FeatureQuery(channels=["v0"]), method="range", upper=10)
    result, _ = preview_qc(store, request, [])

    assert set(result["input_context"]["libraries"]) == {"numpy", "scipy", "scikit-learn"}
    assert all(value != "unknown" for value in result["input_context"]["libraries"].values())


@pytest.mark.parametrize("scaling", ["robust", "standard"])
def test_pca_missing_values_are_explicit_and_deterministic(tmp_path, scaling):
    matrix = [[1, 4, 2, np.nan], [2, 3, 2, np.nan], [3, 2, 2, np.nan],
              [4, 1, 2, np.nan], [5, np.nan, 2, np.nan], [np.nan, np.nan, 2, np.nan]]
    store = numeric_store(tmp_path, matrix)
    request = ForceQcRequest(mode="pca", scaling=scaling, query=FeatureQuery(channels=["v0", "v1", "v2", "v3"]))
    result, frozen = preview_qc(store, request, [])
    assert result["unprojected_ids"] == ["n5"]
    assert len(result["points"]) == 6 and len(result["scores"]) == 5
    assert result["preprocessing"]["imputed_counts"] == [0, 1]
    assert [item["id"] for item in result["dropped_features"]] == ["v2", "v3"]
    assert np.isnan(frozen.X[4, 1]) and np.isnan(store.sdata.tables["mech"].X[4, 1])
    assert preview_qc(store, request, [])[0]["scores"] == result["scores"]
    request.missing_policy = "complete_cases"
    complete, _ = preview_qc(store, request, [])
    assert complete["unprojected_ids"] == ["n4", "n5"]
    assert complete["preprocessing"]["imputed_counts"] == [0, 0]
    assert result["preview_hash"] != complete["preview_hash"]


def test_invalid_populations_and_pca_are_rejected(tmp_path):
    store = numeric_store(tmp_path, [[1, 2], [1, 2], [1, 2]])
    with pytest.raises(ValueError, match="nonconstant"):
        preview_qc(store, ForceQcRequest(mode="pca", query=FeatureQuery(channels=["v0", "v1"])), [])
    with pytest.raises(ValueError, match="five finite"):
        preview_qc(store, ForceQcRequest(query=FeatureQuery(channels=["v0"])), [])
    with pytest.raises(ValueError, match="No points"):
        preview_qc(store, ForceQcRequest(query=FeatureQuery(channels=["v0"], site_ids=[])), [])


def test_pca_infinities_are_missing_not_imputation_targets(tmp_path):
    store = numeric_store(tmp_path, [[1, 4], [2, 3], [3, 2], [4, 1], [np.inf, 5], [np.inf, 6], [np.inf, 7], [np.inf, 8]])
    request = ForceQcRequest(mode="pca", query=FeatureQuery(channels=["v0", "v1"]))
    result, frozen = preview_qc(store, request, [])
    assert result["preprocessing"]["medians"][0] == 2.5
    assert result["preprocessing"]["imputed_counts"] == [4, 0]
    assert np.isinf(frozen.X[4, 0]) and result["points"][4]["values"][0] is None


def test_qc_limits_and_invalid_parameters(tmp_path):
    store = numeric_store(tmp_path, np.zeros((3, 33)))
    with pytest.raises(ValueError, match="at most 32"):
        preview_qc(store, ForceQcRequest(mode="pca", query=FeatureQuery(channels=list(store.sdata.tables["mech"].var_names))), [])
    store = numeric_store(tmp_path, np.arange(50_001))
    with pytest.raises(ValueError, match="50,000"):
        preview_qc(store, ForceQcRequest(query=FeatureQuery(channels=["v0"])), [])
    with pytest.raises(ValueError, match="unavailable niche"):
        preview_qc(store, ForceQcRequest(query=FeatureQuery(channels=["v0"], site_ids=["unknown"])), [])


def test_status_review_includes_failed_and_missing_measurements(tmp_path):
    store = fixture_store(tmp_path)
    record = publish_set(store, RUN)
    feature = next(item for item in record["features"] if item["metric"] == "tau_fast_s")
    request = ForceQcRequest(method="status", query=FeatureQuery(feature_refs=[reference(record, feature)], quality=list(QUALITY)))
    result, _ = preview_qc(store, request, [])
    assert result["candidate_ids"] == ["n3", "n4"]
    failed = next(item for item in record["features"] if item["node_id"] == "elasticity")
    request.query = FeatureQuery(feature_refs=[reference(record, failed)], quality=list(QUALITY))
    result, _ = preview_qc(store, request, [])
    assert result["candidate_ids"] == ["n0", "n1", "n2", "n3", "n4"]
    assert all(point["values"] == [None] for point in result["points"])


def test_commit_restore_provenance_exclusions_and_snapshot(tmp_path):
    fixture = fixture_store(tmp_path / "source")
    store = MechStore.create(tmp_path / "qc.mscape.zarr", "QC")
    store.put_table(fixture.sdata.tables["mech"])
    shutil.copytree(fixture.path / "preprocessing", store.path / "preprocessing")
    record = publish_set(store, RUN)
    features = [next(item for item in record["features"] if item["metric"] == metric) for metric in ("tau_fast_s", "tau_slow_s")]
    original = store.sdata.tables["mech"].X.copy()
    files = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (store.path / "preprocessing/runs").rglob("*.json")}
    request = ForceQcRequest(mode="pca", query=FeatureQuery(feature_refs=[reference(record, f) for f in features], quality=list(QUALITY)))
    app = create_app(token="test-token")
    with TestClient(app) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        prefix = f"/projects/{key}"
        response = client.post(f"{prefix}/force-qc/preview", json=request.model_dump())
        assert response.status_code == 200, response.text
        result = response.json()
        body = {"request": request.model_dump(), "preview_hash": result["preview_hash"], "niche_ids": ["n5"], "classification": "no_contact", "note": "Review fixture only"}
        assert client.post(f"{prefix}/force-qc/exclusions", json={**body, "preview_hash": "stale"}).status_code == 409
        assert client.post(f"{prefix}/force-qc/exclusions", json={**body, "niche_ids": ["foreign"]}).status_code == 400
        assert client.post(f"{prefix}/force-qc/exclusions", json={**body, "classification": "other", "note": ""}).status_code == 400
        committed = client.post(f"{prefix}/force-qc/exclusions", json=body)
        assert committed.status_code == 200, committed.text
        review, group = committed.json()["review"], committed.json()["group"]
        assert group["qc_review_id"] == review["id"] and group["excluded"]
        frozen = read_h5ad(store.path / review["input_path"])
        assert frozen.n_obs == 6 and np.isnan(frozen.X[5]).all()
        assert client.post(f"{prefix}/force-qc/exclusions", json=body).status_code == 409
        assert client.get(f"{prefix}/sites").json()["total"] == 5
        assert client.get(f"{prefix}/observations").json()["total"] == 5
        assert client.get(f"{prefix}/observations?include_excluded=true").json()["total"] == 6
        assert len(pd.read_csv(io.StringIO(client.get(f"{prefix}/export/table").text))) == 5
        export = pd.read_csv(io.StringIO(client.get(f"{prefix}/export/table?include_excluded=true").text))
        assert len(export) == 6 and export.qc_excluded.sum() == 1
        assert client.get(f"{prefix}/sites/n5").status_code == 200
        reopened = MechStore.open(store.path)
        assert feature_summary(reopened, request.query)["total"] == 5
        analysis = AnalysisRequest(kind="pca", channels=["young_modulus"], quality=["not_assessed"], missing_policy="complete_cases")
        _, _, _, snapshot = prepare_inputs(reopened, analysis, load_workspace(store.path).groups)
        assert snapshot["n_included"] == 5 and snapshot["n_excluded"] == 1
        client.put(f"{prefix}/workspace/view", json={"mode": "explore"})
        assert len(client.get(f"{prefix}/workspace").json()["qc_reviews"]) == 1
        assert client.put(f"{prefix}/groups/{group['id']}", json={"excluded": False}).status_code == 200
        assert client.get(f"{prefix}/sites").json()["total"] == 6
        assert client.post(f"{prefix}/force-qc/preview", json=request.model_dump()).json()["preview_hash"] == result["preview_hash"]
        portable = create_snapshot(reopened, tmp_path / "qc.mscape", compact=True)
        restored = extract_snapshot(portable, tmp_path / "restored")
        assert load_workspace(restored).qc_reviews[0].id == review["id"]
        assert (restored / review["input_path"]).is_file()
        app.state.srv.read_only_paths.add(str(store.path.resolve()))
        assert client.post(f"{prefix}/force-qc/exclusions", json=body).status_code == 409
        assert client.post(f"{prefix}/force-qc/preview", json=request.model_dump()).status_code == 200
    np.testing.assert_array_equal(MechStore.open(store.path).sdata.tables["mech"].X, original)
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in files.items())


def test_outlier_commit_cannot_exclude_non_candidates(tmp_path):
    store = MechStore.create(tmp_path / "qc.mscape.zarr", "QC")
    store.put_table(numeric_store(tmp_path, [1, 2, 3, 4, 5, 100]).sdata.tables["mech"])
    request = ForceQcRequest(query=FeatureQuery(channels=["v0"]), method="range", upper=10)
    with TestClient(create_app(token="test-token")) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        prefix = f"/projects/{key}/force-qc"
        preview = client.post(f"{prefix}/preview", json=request.model_dump()).json()
        body = {"request": request.model_dump(), "preview_hash": preview["preview_hash"], "classification": "statistical_outlier"}
        assert client.post(f"{prefix}/exclusions", json={**body, "niche_ids": ["n0"]}).status_code == 400
        assert client.post(f"{prefix}/exclusions", json={**body, "niche_ids": ["n5"]}).status_code == 200


def test_force_qc_preview_returns_404_for_missing_project(tmp_path):
    request = ForceQcRequest(query=FeatureQuery(channels=["young_modulus"]))
    with TestClient(create_app(token="test-token")) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        key = _key(tmp_path / "missing.mscape.zarr")
        response = client.post(f"/projects/{key}/force-qc/preview", json=request.model_dump())

    assert response.status_code == 404
    assert "no store" in response.json()["detail"]


def test_cohort_summary_handles_all_sites_excluded(tmp_path):
    store = MechStore.create(tmp_path / "cohort.mscape.zarr", "QC")
    store.put_table(numeric_store(tmp_path, [1, 2, 3, 4, 5, 6]).sdata.tables["mech"])
    document = load_workspace(store.path)
    document.groups.append(SelectionGroup(name="Excluded", niche_ids=[f"n{i}" for i in range(6)], excluded=True))
    save_workspace(store.path, document)
    with TestClient(create_app(token="test-token")) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        prefix = f"/projects/{key}"
        cohort = client.post(f"{prefix}/cohorts", json={"name": "QC cohort", "samples": [{"sample_id": "s", "project_path": str(store.path), "condition": "test"}]})
        assert cohort.status_code == 200, cohort.text
        result = client.get(f"{prefix}/cohorts/{cohort.json()['id']}/summary")
        assert result.status_code == 200, result.text
        sample = result.json()["samples"][0]
        assert sample["n_sites"] == 0 and sample["medians"] == {"v0": None} and sample["missing_fraction"] == {"v0": None}


def test_raster_and_interpolation_honor_exclusions_without_mutating_values(tmp_path):
    from spatialdata.transformations import Identity
    from mechscape.application.interpolation import run_interpolation
    from .test_interpolation import _interpolation_store
    store = _interpolation_store(tmp_path / "raster.mscape.zarr")
    table = store.sdata.tables["mech"]
    table.obs["acquisition_id"] = "a"
    table.obs["pixel_row"] = np.repeat(np.arange(3), 3)
    table.obs["pixel_column"] = np.tile(np.arange(3), 3)
    original = table.X.copy()
    store.put_qi_image(original.reshape(1, 3, 3), name="a", transformation=Identity())
    store.manifest["scan_catalog"]["acquisitions"] = [{"id": "a", "element": "a", "collection_id": "collection-a",
        "grid": {"x": 3, "y": 3}, "channels": [{"quantity": "young_modulus", "index": 0, "frequency_hz": None}], "positioned": False}]
    document = load_workspace(store.path)
    document.groups.append(SelectionGroup(name="Excluded", niche_ids=[str(table.obs_names[0])], excluded=True))
    save_workspace(store.path, document)
    png, _ = scan_image_png(store, "a", "young_modulus")
    pixels = np.asarray(Image.open(io.BytesIO(png)))
    assert pixels[0, 0, 3] == 0 and pixels[0, 1, 3] == 255
    layer = run_interpolation(store, {"collection_id": "collection-a", "quantity": "young_modulus", "method": "nearest"})
    assert layer["source_points"] == 8
    np.testing.assert_array_equal(store.sdata.tables["mech"].X, original)
