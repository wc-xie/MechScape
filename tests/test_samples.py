"""Sample identity, portable source references, and import isolation."""

import errno
import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from mechscape.samples import AcquisitionSource, bind_sample, catalog, discover_samples, load_sample, update_sample, write_catalog
from mechscape.api.app import create_app
from mechscape.application.imports.inspection import inspect_import


def tree(tmp_path):
    root = tmp_path / "omics_data"
    for folder in (
        "By-Tissue/Lung/spatial_mechanomics_WTI", "By-Tissue/Lung/spatial_mechanomics_HQ", "By-Tissue/Lung/masson",
        "By-Project/Mechscape_Paper/Comparison/Group_1/Lung/spatial_mechanomics",
        "By-Project/Mechscape_Paper/Comparison/Group_2/Lung/spatial_mechanomics",
        "By-Project/Mechscape_Paper/Paired/spatial_mechanomics-c-d3-kj-2",
        "By-Project/Mechscape_Paper/Paired/spatial_transcriptomics/c_d3_kj_2",
        "By-Project/Mechscape_Paper/Paired/spatial_transcriptomics/d_kj_d3_2",
        "By-Project/Mechscape_Paper/Paired/single_cell",
        "By-Project/Mechscape_Paper/Paired/spatial_transcriptomics/aggr",
        "By-Project/Mechscape_Paper/Comparison/_deprecated_/Lung/spatial_mechanomics",
        "By-Tissue/Lung/Explore/Test/spatial_mechanomics",
    ):
        (root / folder).mkdir(parents=True)
    st = root / "By-Project/Mechscape_Paper/Paired/spatial_transcriptomics"
    for name in ("c_d3_kj_2", "d_kj_d3_2", "aggr"):
        (st / name / "filtered_feature_bc_matrix.h5").write_bytes(b"fixture")
    (root / "By-Tissue/Lung/masson/lung.svs").write_bytes(b"source-slide")
    return root


def test_discovery_preserves_sample_acquisition_and_modality_boundaries(tmp_path):
    root = tree(tmp_path)
    samples = discover_samples(root)
    assert len(samples) == 5
    lung = next(sample for sample in samples if sample.study_name == "Tissue atlas")
    assert len([source for source in lung.acquisitions if source.modality == "mechanomics"]) == 2
    assert next(source for source in lung.acquisitions if source.modality == "histology").images == ["By-Tissue/Lung/masson/lung.svs"]
    pairs = [sample for sample in samples if sample.study_name == "Paired"]
    assert len(pairs) == 2
    paired = next(sample for sample in pairs if sample.name == "c-d3-kj-2")
    assert {source.modality for source in paired.acquisitions} == {"mechanomics", "spatial_transcriptomics"}
    assert paired.acquisitions[1].relationship == "unknown"
    assert paired.acquisitions[1].pixel_size_um is None
    unmatched = next(sample for sample in pairs if sample.name == "d_kj_d3_2")
    assert len(unmatched.acquisitions) == 1
    groups = [sample for sample in samples if sample.group]
    assert {sample.group for sample in groups} == {"Group_1", "Group_2"}
    assert len({sample.id for sample in samples}) == 5


def test_paper_sample_folders_and_transcriptonics_spelling(tmp_path):
    root = tmp_path / "omics_data"
    study = root / "By-Project/MechScape_Paper/Paired"
    for name in ("MI_Day3_Sample1", "MI_Day14_Sample1"):
        (study / name / f"spatial_mechanomics-{name}").mkdir(parents=True)
        (study / name / f"spatial_transcriptonics-{name}").mkdir()
    (study / "single_cell _dataset").mkdir()
    samples = discover_samples(root)
    assert {sample.name for sample in samples} == {"MI_Day3_Sample1", "MI_Day14_Sample1"}
    assert all({source.modality for source in sample.acquisitions} == {"mechanomics", "spatial_transcriptomics"} for sample in samples)
    assert all(source.association_basis == "sample_folder" and source.relationship == "unknown" for sample in samples for source in sample.acquisitions)
    write_catalog(study.parent)
    whole = catalog(root)
    scoped = catalog(study.parent)
    assert {sample["id"] for sample in scoped["samples"]} == {sample["id"] for sample in whole["samples"]}
    assert scoped["root"] == str(study.parent)
    for sample in scoped["samples"]:
        assert str(root / "catalog") in sample["manifest_path"]
        assert len(sample["reference_sources"]) == 1


def test_stale_catalog_warns_and_direct_import_discovers_new_source(tmp_path, monkeypatch):
    from mechscape.io.project_root import binding_for_source
    root = tree(tmp_path)
    monkeypatch.setenv("MECHSCAPE_DATA_ROOT", str(root))
    write_catalog(root)
    old = root / "By-Tissue/Lung/spatial_mechanomics_WTI"
    renamed = old.with_name("spatial_mechanomics_new")
    old.rename(renamed)
    assert any("moved" in warning for warning in catalog(root)["warnings"])
    binding = binding_for_source(renamed)
    assert binding is not None
    assert binding.sample.name == "Lung"
    write_catalog(root)
    row = next(sample for sample in catalog(root)["samples"] if sample["name"] == "Lung" and sample["study_name"] == "Tissue atlas")
    assert any(source["source_path"] == str(renamed) and source["available"] for source in row["acquisitions"])
    assert any(source["source_path"] == str(old) and not source["available"] for source in row["acquisitions"])


@pytest.mark.parametrize("keep_legacy_manifest", [True, False])
def test_missing_indexed_manifest_recovers_browsing_binding_and_rescan(tmp_path, monkeypatch, keep_legacy_manifest):
    from mechscape.io.project_root import binding_for_source
    root = tree(tmp_path)
    monkeypatch.setenv("MECHSCAPE_DATA_ROOT", str(root))
    write_catalog(root)
    before = catalog(root)
    row = next(item for item in before["samples"] if item["study_name"] == "Tissue atlas")
    update_sample(row["manifest_path"], {"specimen_id": "curated-mouse"})
    original = Path(row["manifest_path"])
    index_path = root / "catalog/library.yaml"
    index = yaml.safe_load(index_path.read_text())
    index["samples"] = ["By-Tissue/Lung/sample.yaml" if item == original.relative_to(root).as_posix() else item
                        for item in index["samples"]]
    index_path.write_text(yaml.safe_dump(index))
    if not keep_legacy_manifest:
        original.unlink()
    untouched_index = index_path.read_bytes()
    recovered = catalog(root)
    assert len(recovered["samples"]) == len(before["samples"])
    missing_manifest = str(root / "By-Tissue/Lung/sample.yaml")
    assert any("missing sample manifest" in warning and missing_manifest in warning
               for warning in recovered["warnings"])
    assert index_path.read_bytes() == untouched_index  # Browsing must not repair on disk.
    sample = next(item for item in recovered["samples"] if item["id"] == row["id"])
    assert sample["manifest_path"] == (str(original) if keep_legacy_manifest else "")
    if keep_legacy_manifest:
        assert sample["specimen_id"] == "curated-mouse"
    acquisition = next(item for item in sample["acquisitions"] if item["modality"] == "mechanomics")
    binding = binding_for_source(acquisition["source_path"])
    assert binding.sample.id == row["id"]
    assert binding.acquisition_id == acquisition["id"]
    with TestClient(create_app(token="sample-test")) as client:
        client.headers["Authorization"] = "Bearer sample-test"
        assert client.get("/samples", params={"root": str(root)}).status_code == 200
        result = client.post("/samples/catalog", json={"root": str(root)})
        assert result.status_code == 200, result.text
        assert not result.json()["warnings"]
    repaired = catalog(root)
    assert {item["id"] for item in repaired["samples"]} == {item["id"] for item in before["samples"]}
    if keep_legacy_manifest:
        assert next(item for item in repaired["samples"] if item["id"] == row["id"])["specimen_id"] == "curated-mouse"


def test_manifest_errors_distinguish_missing_oversized_and_malformed(tmp_path):
    from mechscape.samples import _read_yaml
    path = tmp_path / "sample.yaml"
    with pytest.raises(FileNotFoundError, match="Manifest not found") as missing:
        _read_yaml(path)
    assert str(path) in str(missing.value)
    path.write_bytes(b"#" * 2_000_001)
    with pytest.raises(ValueError, match="exceeds 2 MB"):
        _read_yaml(path)
    root = tree(tmp_path)
    write_catalog(root)
    manifest = Path(catalog(root)["samples"][0]["manifest_path"])
    manifest.write_bytes(b"#" * 2_000_001)
    with pytest.raises(ValueError, match="exceeds 2 MB"):
        catalog(root)
    manifest.write_text("sample: [invalid")
    with pytest.raises(ValueError, match="Malformed manifest YAML"):
        catalog(root)


def test_metadata_only_catalog_and_preserved_curation(tmp_path):
    root = tree(tmp_path)
    sources = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    report = write_catalog(root)
    assert report["samples"] == 5 and report["source_files_modified"] == 0
    rows = catalog(root)["samples"]
    row = next(sample for sample in rows if sample["name"] == "c-d3-kj-2")
    update_sample(row["manifest_path"], {"specimen_id": "mouse-A", "section_id": "section-2", "condition": "Control"})
    source = next(item for item in row["acquisitions"] if item["modality"] == "mechanomics")
    (root / source["path"] / "new.mscape.zarr").mkdir()
    write_catalog(root)
    curated = next(item for item in catalog(root)["samples"] if item["id"] == row["id"])
    assert curated["specimen_id"] == "mouse-A"
    assert curated["section_id"] == "section-2"
    assert curated["condition"] == "Control"
    assert curated["acquisitions"][0]["project_paths"] == [str(root / source["path"] / "new.mscape.zarr")]
    assert all((root / path).read_bytes() == value for path, value in sources.items())
    references = [yaml.safe_load(path.read_text())["reference_sources"] for path in (root / "catalog/studies").glob("*/study.yaml")]
    assert any(sources and sources[0]["modality"] == "single_cell" for sources in references)


def test_paper_directory_case_and_study_references(tmp_path):
    root = tree(tmp_path)
    paper = root / "By-Project/Mechscape_Paper"
    temporary = paper.with_name("rename-in-progress")
    paper.rename(temporary)
    temporary.rename(paper.with_name("MechScape_Paper"))
    write_catalog(root)
    paired = next(sample for sample in catalog(root)["samples"] if sample["name"] == "c-d3-kj-2")
    assert "/MechScape_Paper/" in paired["acquisitions"][0]["path"]
    assert len(paired["reference_sources"]) == 1
    assert paired["reference_sources"][0]["modality"] == "single_cell"
    assert paired["reference_sources"][0]["relationship"] == "reference"
    ids = {sample["id"] for sample in catalog(root)["samples"]}
    write_catalog(root)
    assert {sample["id"] for sample in catalog(root)["samples"]} == ids


def test_relocation_and_offline_sources(tmp_path):
    root = tree(tmp_path)
    write_catalog(root)
    original = catalog(root)["samples"]
    target = tmp_path / "relocated"
    shutil.move(str(root), target)
    rows = catalog(target)["samples"]
    assert {item["id"] for item in rows} == {item["id"] for item in original}
    assert all(source["source_path"].startswith(str(target)) for row in rows for source in row["acquisitions"])
    row = rows[0]
    shutil.rmtree(row["acquisitions"][0]["source_path"])
    assert catalog(target)["samples"][0]["acquisitions"][0]["available"] is False


@pytest.mark.parametrize("path", [
    "../outside", "/absolute", "C:\\outside", "C:/outside", "C:outside",
    "//server/share", "a/../../outside",
])
def test_escaped_references_rejected(path):
    with pytest.raises(ValueError, match="relative"):
        AcquisitionSource(id="a" * 16, name="source", modality="mechanomics", path=path)


def test_wrong_acquisition_binding_rejected(tmp_path):
    root = tree(tmp_path)
    write_catalog(root)
    row = next(item for item in catalog(root)["samples"] if item["name"] == "c-d3-kj-2")
    afm = row["acquisitions"][0]
    binding = bind_sample(row["manifest_path"], afm["id"], afm["source_path"])
    assert binding.sample.id == row["id"]
    with pytest.raises(ValueError, match="does not match"):
        bind_sample(row["manifest_path"], afm["id"], root)
    with pytest.raises(ValueError, match="mechanomics"):
        bind_sample(row["manifest_path"], row["acquisitions"][1]["id"])


def test_symlink_sources_cannot_escape_dataset_root(tmp_path):
    root = tree(tmp_path)
    write_catalog(root)
    row = next(item for item in catalog(root)["samples"] if item["name"] == "c-d3-kj-2")
    afm = row["acquisitions"][0]
    source = Path(afm["source_path"])
    source.rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        source.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        unavailable = error.errno in {errno.EPERM, errno.EACCES, errno.ENOSYS, errno.EOPNOTSUPP}
        if unavailable or getattr(error, "winerror", None) in {1, 50, 1314}:
            pytest.skip("The test filesystem does not permit directory symlinks")
        raise
    with pytest.raises(ValueError, match="symlink"):
        load_sample(row["manifest_path"])


def test_multiframe_parent_cannot_be_imported_as_one_experiment(tmp_path):
    root = tree(tmp_path)
    with pytest.raises(ValueError, match="several AFM"):
        inspect_import(root / "By-Tissue/Lung")


def test_library_authentication_metadata_and_bad_manifests(tmp_path):
    root = tree(tmp_path)
    app = create_app(token="sample-test")
    with TestClient(app) as client:
        assert client.get("/samples", params={"root": str(root)}).status_code == 401
        client.headers["Authorization"] = "Bearer sample-test"
        response = client.post("/samples/catalog", json={"root": str(root)})
        assert response.status_code == 200, response.text
        row = response.json()["samples"][0]
        body = {"manifest_path": row["manifest_path"], "changes": {"specimen_id": "mouse-B"}}
        assert client.put("/samples/metadata", json=body).status_code == 200
        body["changes"] = {"id": "b" * 16}
        assert client.put("/samples/metadata", json=body).status_code == 400
        (root / "catalog/library.yaml").write_text("schema_version: '1.0'\nsamples: false\n")
        assert client.get("/samples", params={"root": str(root)}).status_code == 400


def measurement_store(path):
    import numpy as np
    import pandas as pd
    from anndata import AnnData
    from mechscape.io.store import MechStore

    store = MechStore.create(path, "Original acquisition label")
    store.put_table(AnnData(np.array([[1.], [2.], [3.]]),
        obs=pd.DataFrame({"niche_id": ["n0", "n1", "n2"]}, index=["n0", "n1", "n2"]),
        var=pd.DataFrame(index=["young_modulus"]), obsm={"spatial": np.array([[0., 0.], [1., 0.], [2., 0.]])}))
    return store


def test_project_link_snapshot_and_independent_cohort_guard(tmp_path):
    import numpy as np
    from mechscape.io.snapshot import create_snapshot, extract_snapshot
    from mechscape.io.workspace import load_workspace
    from mechscape.io.store import MechStore

    root = tree(tmp_path)
    row = next(sample for sample in discover_samples(root) if sample.study_name == "Tissue atlas")
    afm = [source for source in row.acquisitions if source.modality == "mechanomics"]
    stores = [measurement_store(root / source.path / "existing.mscape.zarr") for source in afm]
    write_catalog(root)
    entry = next(sample for sample in catalog(root)["samples"] if sample["id"] == row.id)
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        projects = []
        for source, store in zip(afm, stores):
            result = client.post("/projects", json={"store_path": str(store.path), "sample_manifest": entry["manifest_path"], "acquisition_id": source.id})
            assert result.status_code == 200, result.text
            projects.append(result.json())
            assert result.json()["sample_binding"]["sample"]["id"] == row.id
            assert result.json()["sample_id"] == "Original acquisition label"
            np.testing.assert_array_equal(MechStore.open(store.path).sdata.tables["mech"].X, [[1.], [2.], [3.]])
        body = {"name": "Acquisition comparison", "samples": [{"project_path": project["path"], "sample_id": project["sample_id"]} for project in projects]}
        prefix = f"/projects/{projects[0]['key']}/cohorts"
        assert client.post(prefix, json=body).status_code == 409
        body["samples"][1]["included"] = False
        created = client.post(prefix, json=body)
        assert created.status_code == 200, created.text
        assert created.json()["samples"][0]["sample_uid"] == row.id
        body["samples"][1]["included"] = True
        assert client.put(prefix + "/" + created.json()["id"], json=body).status_code == 409
    snapshot = create_snapshot(stores[0], tmp_path / "identity.mscape", compact=True)
    restored = extract_snapshot(snapshot, tmp_path / "restored")
    assert load_workspace(restored).sample_binding.sample.id == row.id
    assert load_workspace(restored).schema_version == "1.2"


def test_import_publishes_sample_binding_with_workspace(tmp_path, monkeypatch):
    import time
    from mechscape.server import app as server_app
    from mechscape.io.workspace import load_workspace

    root = tree(tmp_path)
    write_catalog(root)
    row = next(sample for sample in catalog(root)["samples"] if sample["name"] == "c-d3-kj-2")
    source = row["acquisitions"][0]
    tiling = Path(source["source_path"]) / "tiling-01"
    tiling.mkdir()
    def tilt(_store, _config, *, force=False):
        return {"n_tiles": 1}
    def scans(store, _config, *, force=False):
        import numpy as np
        import pandas as pd
        from anndata import AnnData
        store.put_table(AnnData(np.array([[1.]]), obs=pd.DataFrame({"niche_id": ["n0"]}, index=["n0"]),
            var=pd.DataFrame(index=["young_modulus"]), obsm={"spatial": np.array([[0., 0.]])}))
        return {"n_sites": 1}
    monkeypatch.setattr(server_app, "_load_stage_op", lambda name: tilt if name == "tilt_merge" else scans)
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        started = client.post("/imports", json={"source_folder": source["source_path"], "base_dir": source["source_path"],
            "sample_id": "sample-binding", "tiling_folder": str(tiling), "sample_manifest": row["manifest_path"], "acquisition_id": source["id"]})
        assert started.status_code == 200, started.text
        for _ in range(100):
            job = client.get("/imports/" + started.json()["job_id"]).json()
            if job["status"] not in {"queued", "running"}: break
            time.sleep(.05)
        assert job["status"] == "done", job.get("error")
        assert job["metrics"]["project"]["sample_binding"]["sample"]["id"] == row["id"]
        state = load_workspace(Path(job["metrics"]["destination"]))
        assert state.sample_binding.sample.id == row["id"]
