"""Guided import preflight and background execution."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from anndata import AnnData

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from mechscape.io.jpk import JpkFile  # noqa: E402
from mechscape.server import import_wizard  # noqa: E402
from mechscape.api.app import create_app  # noqa: E402


def test_import_inspection_reports_position_and_fit_gaps(tmp_path, monkeypatch):
    source = tmp_path / "Pancreas"
    tiling = source / "tiling-01"
    tiling.mkdir(parents=True)
    acquisitions = [source / f"map-{index}.jpk-force-map" for index in range(3)]
    for path in acquisitions:
        path.touch()
    (tiling / "optical-calibration-001.jpk-opt-cal").touch()

    monkeypatch.setattr(import_wizard, "enumerate_jpk_files", lambda _path: acquisitions)
    monkeypatch.setattr(
        import_wizard,
        "read_jpk_meta",
        lambda path: JpkFile(path, "force-map", "", 1.0, 2.0, 10.0, 10.0, 4, 4),
    )
    monkeypatch.setattr(import_wizard, "find_processed_dir", lambda _path: source / "processed")
    monkeypatch.setattr(
        import_wizard,
        "find_processed_tsv",
        lambda path, _processed: source / f"{path.stem}.tsv" if path != acquisitions[-1] else None,
    )
    monkeypatch.setattr(
        import_wizard,
        "estimate_merge_memory_gb",
        lambda *_args, **_kwargs: {"n_tiles": 1, "canvas_px": (1200, 900), "estimated_gb": 0.03},
    )

    result = import_wizard.inspect_import(source)

    assert result["sample_id"] == "Pancreas"
    assert result["tiling_folder"] == str(tiling.resolve())
    assert result["n_acquisitions"] == 3
    assert result["n_positioned"] == 3
    assert result["n_processed"] == 2
    assert result["n_missing_processed"] == 1
    assert result["can_start"] is True
    assert any("empty values" in warning for warning in result["warnings"])


def test_import_inspection_api_treats_blank_optional_paths_as_auto(tmp_path, monkeypatch):
    source = tmp_path / "Colon"
    tiling = source / "tiling-01"
    tiling.mkdir(parents=True)
    acquisition = source / "map-1.jpk-force-map"
    acquisition.touch()
    (tiling / "optical-calibration-001.jpk-opt-cal").touch()

    monkeypatch.setattr(import_wizard, "enumerate_jpk_files", lambda _path: [acquisition])
    monkeypatch.setattr(
        import_wizard,
        "read_jpk_meta",
        lambda path: JpkFile(path, "force-map", "", 1.0, 2.0, 10.0, 10.0, 4, 4),
    )
    monkeypatch.setattr(import_wizard, "find_processed_dir", lambda _path: None)
    monkeypatch.setattr(import_wizard, "find_processed_tsv", lambda *_args: None)
    monkeypatch.setattr(
        import_wizard,
        "estimate_merge_memory_gb",
        lambda *_args, **_kwargs: {"n_tiles": 1, "canvas_px": (1200, 900), "estimated_gb": 0.03},
    )

    with TestClient(create_app(token="t")) as client:
        response = client.post(
            "/imports/inspect",
            headers={"Authorization": "Bearer t"},
            json={
                "source_folder": str(source),
                "sample_id": "",
                "tiling_folder": "",
                "base_dir": "",
            },
        )

    assert response.status_code == 200
    result = response.json()
    assert result["tiling_folder"] == str(tiling.resolve())
    assert result["base_dir"] == str(source.resolve())
    assert result["n_tiles"] == 1
    assert result["n_acquisitions"] == 1


def test_existing_root_project_is_a_preflight_error_not_a_crash(tmp_path, monkeypatch):
    source = tmp_path / "Existing"
    source.mkdir()
    (source / "project.yaml").write_text("existing: project\n")
    monkeypatch.setattr(import_wizard, "enumerate_jpk_files", lambda _path: [])
    result = import_wizard.inspect_import(source)
    assert not result["can_start"]
    assert any("already has a project.yaml" in error for error in result["errors"])


def test_bound_sample_root_resolves_one_selected_acquisition(tmp_path, monkeypatch):
    from .test_samples import tree
    from mechscape.samples import write_catalog, catalog
    root = tree(tmp_path)
    write_catalog(root)
    row = next(sample for sample in catalog(root)["samples"] if sample["study_name"] == "Tissue atlas")
    source = next(item for item in row["acquisitions"] if item["modality"] == "mechanomics")
    monkeypatch.setattr(import_wizard, "enumerate_jpk_files", lambda _path: [])
    result = import_wizard.inspect_import(Path(source["source_path"]).parent, sample_manifest=row["manifest_path"], acquisition_id=source["id"])
    assert result["source_folder"] == source["source_path"]
    assert result["base_dir"] == source["source_path"]
    assert result["sample_binding"]["sample"]["id"] == row["id"]


def test_resume_is_detected_at_sample_root_not_acquisition_folder(tmp_path, monkeypatch):
    from mechscape.io.store import MechStore
    source = tmp_path / "Sample/spatial_mechanomics"
    source.mkdir(parents=True)
    MechStore.create(source.parent / ".data.mscape.zarr.importing-test.zarr", "Sample")
    monkeypatch.setattr(import_wizard, "enumerate_jpk_files", lambda _path: [])
    result = import_wizard.inspect_import(source)
    assert result["resumable"]
    assert result["existing_state"] == "partial"


def test_study_folder_cannot_mix_multiple_samples(tmp_path):
    for name in ("Sample1", "Sample2"):
        (tmp_path / name / "spatial_mechanomics").mkdir(parents=True)
    with pytest.raises(ValueError, match="one biological sample"):
        import_wizard.inspect_import(tmp_path)


def test_prefixed_processed_exports_are_not_raw_acquisition_folders(tmp_path, monkeypatch):
    from .test_samples import tree
    from mechscape.samples import write_catalog, catalog
    root = tree(tmp_path)
    source = root / "By-Tissue/Lung/spatial_mechanomics_WTI"
    for suffix in ("_processed-2026.10.16", "_processed-2026.10.18", ".mscape.zarr"):
        (source / f"spatial_mechanomics_Lung{suffix}").mkdir()
    write_catalog(root)
    row = next(sample for sample in catalog(root)["samples"] if sample["study_name"] == "Tissue atlas")
    acquisition = next(item for item in row["acquisitions"] if item["source_path"] == str(source))
    monkeypatch.setattr(import_wizard, "enumerate_jpk_files", lambda _path: [])
    for selection in (source, source.parent):
        result = import_wizard.inspect_import(selection, sample_manifest=row["manifest_path"], acquisition_id=acquisition["id"], base_dir=selection)
        assert result["source_folder"] == str(source)
        assert result["base_dir"] == str(source)


def test_import_job_publishes_only_after_both_stages(tmp_path, monkeypatch):
    from mechscape.server import app as server_app
    from mechscape.io.store import MechStore

    def reject_full_metadata_walk(*_args, **_kwargs):
        raise AssertionError("Import finalization must not walk every image's metadata")
    monkeypatch.setattr(MechStore, "persist_metadata", reject_full_metadata_walk)

    source = tmp_path / "Colon"
    tiling = source / "tiling-01"
    tiling.mkdir(parents=True)

    def fake_tilt(_store, _config, *, force=False):
        assert force is False
        return {"n_tiles": 2}

    def fake_build(store, _config, *, force=False):
        assert force is False
        table = AnnData(
            X=np.array([[np.nan]], dtype="float32"),
            obs=pd.DataFrame(
                {"niche_id": ["001"], "label": ["unknown"], "has_values": [False]},
                index=["001"],
            ),
            var=pd.DataFrame(index=pd.Index(["young_modulus"], name="channel")),
            obsm={"spatial": np.array([[1.0, 2.0]])},
        )
        store.put_table(table)
        return {"n_sites": 1, "n_sites_with_values": 0, "channels": ["young_modulus"]}

    monkeypatch.setattr(
        server_app,
        "_load_stage_op",
        lambda name: fake_tilt if name == "tilt_merge" else fake_build,
    )

    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        started = client.post(
            "/imports",
            json={
                "source_folder": str(source),
                "sample_id": "Colon-test",
                "tiling_folder": str(tiling),
                "base_dir": str(source),
            },
        )
        assert started.status_code == 200
        job_id = started.json()["job_id"]
        status = {}
        for _ in range(100):
            status = client.get(f"/imports/{job_id}").json()
            if status["status"] not in {"queued", "running"}:
                break
            time.sleep(0.05)

        assert status["status"] == "done", status.get("error")
        assert status["metrics"]["n_sites"] == 1
        assert status["metrics"]["n_sites_with_values"] == 0
        destination = Path(status["metrics"]["destination"])
        assert destination.is_dir()
        assert destination == source / "data.mscape.zarr"
        assert (source / "project.yaml").is_file()
        assert (source / "sample.yaml").is_file()
        assert (source / "workspace.json").is_file()
        assert client.post("/projects", json={"store_path": str(source)}).json()["n_sites"] == 1
        assert not list(source.glob(".*.importing-*.zarr"))
        summary = client.get(f"/projects/{status['metrics']['project_key']}").json()
        assert summary["n_sites"] == 1
        assert summary["n_sites_with_values"] == 0


@pytest.fixture
def tsv_import_source(tmp_path, monkeypatch):
    from mechscape.io import scans
    from .test_scans import STAMP, _meta, _write_dynamic_tsv
    source = tmp_path / "Sample"
    tiling = source / "tiling-01"
    tiling.mkdir(parents=True)
    (tiling / "optical-calibration-001.jpk-opt-cal").touch()
    raw = source / f"map-data-{STAMP}.jpk-force-map"
    raw.touch()
    exported = tmp_path / "JPK Exports"
    exported.mkdir()
    _write_dynamic_tsv(exported / f"map-data-{STAMP}.tsv")
    def metadata(path):
        meta = _meta(path)
        meta.timestamp = scans.extract_timestamp(path.name)
        return meta
    monkeypatch.setattr(import_wizard, "read_jpk_meta", metadata)
    monkeypatch.setattr(scans, "read_jpk_meta", metadata)
    monkeypatch.setattr(import_wizard, "estimate_merge_memory_gb", lambda *_a, **_k: {
        "n_tiles": 1, "canvas_px": (10, 10), "estimated_gb": 0.001,
    })
    return {"source_folder": str(source), "base_dir": str(source), "tiling_folder": str(tiling),
            "sample_id": "Sample", "processing_mode": "jpk_tsv", "processed_dir": str(exported)}


def test_tsv_inspection_and_validation_prevent_empty_measurements(tsv_import_source):
    body = tsv_import_source
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        result = client.post("/imports/inspect", json=body).json()
        assert result["can_start"], result["errors"]
        assert result["tsv_validation"] == {"total": 1, "matched": 1, "issues": []}
        missing = client.post("/imports/inspect", json={**body, "processed_dir": ""}).json()
        assert not missing["can_start"]
        assert "Choose a JPK" in missing["tsv_validation"]["issues"][0]
        assert client.post("/imports", json={**body, "processed_dir": ""}).status_code == 400
        unknown = {**body, "selected_collection_ids": ["stale-collection"]}
        assert not client.post("/imports/inspect", json=unknown).json()["can_start"]
        assert client.post("/imports", json=unknown).status_code == 400
        exported = next(Path(body["processed_dir"]).glob("*.tsv"))
        pd.read_csv(exported, sep="\t").iloc[:2].to_csv(exported, sep="\t", index=False)
        invalid = client.post("/imports", json=body)
        assert invalid.status_code == 400
        assert "expected 4 rows" in invalid.json()["detail"]
        assert not (Path(body["source_folder"]) / "project.yaml").exists()


def test_tsv_import_skips_fitting_and_preserves_values(tsv_import_source, monkeypatch):
    from mechscape.server import app as server_app
    from mechscape.application.processing.import_scans import import_scans
    from mechscape.models.recipes import native_recipe
    from mechscape.io.store import MechStore
    from mechscape.workflow.project import load_project

    def stage(name):
        assert name in {"tilt_merge", "import_scans"}, "TSV import must not invoke fitting"
        return (lambda *_a, **_k: {"n_tiles": 1}) if name == "tilt_merge" else import_scans
    monkeypatch.setattr(server_app, "_load_stage_op", stage)
    body = tsv_import_source
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        recipe = native_recipe()
        rejected = client.post("/imports", json={**body, "preprocessing_recipe": recipe.model_dump(mode="json")})
        assert rejected.status_code == 400
        assert "skips native" in rejected.json()["detail"]
        response = client.post("/imports", json=body)
        assert response.status_code == 200, response.text
        for _ in range(200):
            status = client.get(f"/imports/{response.json()['job_id']}").json()
            if status["status"] not in {"queued", "running"}:
                break
            time.sleep(0.05)
        assert status["status"] == "done", status.get("error")
        assert "preprocess" not in {step["id"] for step in status["metrics"]["steps"]}
        assert status["metrics"]["processing_mode"] == "jpk_tsv"
        store = MechStore.open(status["metrics"]["destination"])
        table = store.sdata.tables["mech"]
        assert table[:, ["young_modulus"]].X.ravel().tolist() == [10, 20, 30, 40]
        assert table.var.loc["young_modulus", "unit"] == "Pa"
        assert table[:, ["storage_modulus"]].layers["freq_10_hz"].ravel().tolist() == [11, 12, 13, 14]
        assert table.obs["source_tsv"].iloc[0].startswith(body["processed_dir"])
        project = load_project(Path(body["source_folder"]) / "project.yaml")
        assert project.import_scans.require_processed is True
        assert project.import_scans.processed_dir == Path(body["processed_dir"])


def test_tsv_validation_only_requires_exports_for_selected_collections(tsv_import_source):
    body = tsv_import_source
    extra = Path(body["source_folder"]) / "unexported" / "map-data-2026.09.19-15.00.00.001.jpk-force-map"
    extra.parent.mkdir()
    extra.touch()
    with TestClient(create_app(token="t")) as client:
        client.headers.update({"Authorization": "Bearer t"})
        result = client.post("/imports/inspect", json=body).json()
        assert not result["can_start"]
        assert result["tsv_validation"]["matched"] == 1
        assert result["tsv_validation"]["total"] == 2
        selected = [item["id"] for item in result["scan_collections"] if item["n_processed"]]
        result = client.post("/imports/inspect", json={**body, "selected_collection_ids": selected}).json()
        assert result["can_start"], result["errors"]
        assert result["tsv_validation"] == {"total": 1, "matched": 1, "issues": []}
