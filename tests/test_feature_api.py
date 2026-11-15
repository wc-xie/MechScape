"""Published parameters survive APIs, export, analysis, and snapshots."""

import csv
import io
import shutil
import time

from fastapi.testclient import TestClient

from mechscape.io.snapshot import create_snapshot, extract_snapshot
from mechscape.io.store import MechStore
from mechscape.application.processing.features import feature_detail, load_set
from mechscape.api.app import _key, create_app
from .test_mechanical_features import RUN, fixture_store, reference


def wait_job(client, prefix, job_id):
    for _ in range(150):
        job = client.get(f"{prefix}/jobs/{job_id}").json()
        if job["status"] not in {"queued", "running"}:
            break
        time.sleep(.02)
    assert job["status"] == "done", job


def test_publication_scope_export_analysis_and_snapshot(tmp_path):
    fixture = fixture_store(tmp_path / "source")
    store = MechStore.create(tmp_path / "api.mscape.zarr", "API parameters")
    store.put_table(fixture.sdata.tables["mech"])
    shutil.copytree(fixture.path / "preprocessing", store.path / "preprocessing")
    with TestClient(create_app(token="test-token")) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]
        prefix = f"/projects/{key}"
        preview = client.post(f"{prefix}/preprocessing/runs/{RUN}/features/preview").json()
        published = client.post(f"{prefix}/feature-sets", json={"run_id": RUN,
            "expected_revision": preview["revision"], "preview_hash": preview["content_hash"]})
        assert published.status_code == 200, published.text
        wait_job(client, prefix, published.json()["job_id"])
        catalog = client.get(f"{prefix}/feature-sets").json()
        record = catalog["sets"][0]
        feature = next(item for item in record["features"] if item["metric"] == "tau_fast_s")
        query = {"feature_refs": [reference(record, feature)], "collection_id": "collection", "limit": 1}
        stats = client.post(f"{prefix}/features/summary", json=query).json()
        assert stats["total"] == 6 and stats["features"][0]["n"] == 5
        page = client.post(f"{prefix}/features/query", json=query).json()
        assert len(page["rows"]) == 1 and page["total"] == 6
        exported = client.post(f"{prefix}/features/query?format=csv", json=query)
        rows = list(csv.DictReader(io.StringIO(exported.text)))
        assert len(rows) == 6 and rows[1][feature["id"]] == "1.1"
        assert rows[1]["parameter_set_hash"] == record["content_hash"]
        empty = client.post(f"{prefix}/features/summary", json={**query, "site_ids": []}).json()
        assert empty["total"] == 0
        sites = client.get(f"{prefix}/sites", params={"channels": feature["id"], "limit": 1}).json()
        assert sites["feature_context"]["unit"] == "s" and len(sites["value_range"]["linear"]) == 101
        exact = client.get(f"{prefix}/features/{feature['id']}/sites/n1").json()
        assert exact["value"] == 1.1 and exact["origin"]["metric_key"] == "pause_4"
        request = {"kind": "pca", "feature_refs": query["feature_refs"], "missing_policy": "complete_cases",
                   "params": {"collection_ids": ["collection"]}}
        ready = client.post(f"{prefix}/analyses/preview", json=request)
        assert ready.status_code == 200, ready.text
        result = client.post(f"{prefix}/analyses", json={**request, "preview_hash": ready.json()["input_hash"]})
        assert result.status_code == 200, result.text
        wait_job(client, prefix, result.json()["job_id"])
        saved = client.get(f"{prefix}/workspace").json()["analyses"][0]
        assert saved["input_snapshot"]["input_hash"] == ready.json()["input_hash"]
        assert (store.path / saved["input_snapshot"]["values_path"]).is_file()
        reopened = MechStore.open(store.path)
        snapshot = create_snapshot(reopened, tmp_path / "parameters.mscape", compact=True)
        restored = MechStore.open(extract_snapshot(snapshot, tmp_path / "reopened"))
        assert load_set(restored)[0]["content_hash"] == record["content_hash"]
        assert feature_detail(restored, "n1", feature["id"])["value"] == 1.1
        assert (restored.path / saved["input_snapshot"]["values_path"]).is_file()
        stale = client.post(f"{prefix}/feature-sets/original/activate", json={"expected_revision": "stale"})
        assert stale.status_code == 400
        restore = client.post(f"{prefix}/feature-sets/original/activate", json={"expected_revision": catalog["revision"]})
        assert restore.status_code == 200
        assert feature["id"] not in client.get(prefix).json()["channels"]


def test_feature_catalog_returns_404_for_missing_project(tmp_path):
    with TestClient(create_app(token="test-token")) as client:
        client.headers.update({"Authorization": "Bearer test-token"})
        response = client.get(f"/projects/{_key(tmp_path / 'missing.mscape.zarr')}/feature-sets")

    assert response.status_code == 404
    assert "no store" in response.json()["detail"]
