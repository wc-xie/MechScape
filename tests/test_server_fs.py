"""Filesystem picker endpoints + open-from-folder."""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from mechscape.api.app import create_app  # noqa: E402

from .conftest import SAMPLE_DIR, SAMPLE_YAML, requires_sample  # noqa: E402


@pytest.fixture
def client():
    c = TestClient(create_app(token="t"), raise_server_exceptions=False)
    c.headers.update({"Authorization": "Bearer t"})
    return c


def test_fs_roots(client, tmp_path, monkeypatch):
    dataset = tmp_path / "dataset"
    (dataset / "data").mkdir(parents=True)
    (dataset / "metadata").mkdir()
    (dataset / "results").mkdir()
    (dataset / "ro-crate-metadata.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("MECHSCAPE_DATA_ROOT", str(dataset))

    r = client.get("/fs/roots").json()
    assert any(x["name"] == "Home" for x in r["roots"])
    data_root = next(x for x in r["roots"] if x["name"] == "MechScape data")
    assert data_root["path"] == dataset.as_posix()
    assert r["roots"][0] == data_root


@requires_sample
def test_fs_list_tags_sample_contents(client):
    L = client.get("/fs", params={"path": str(SAMPLE_DIR)}).json()
    kinds = {e["kind"] for e in L["entries"]}
    assert "tiling" in kinds
    assert "omicslayer_yaml" in kinds
    # backups are hidden
    assert not any(".backup_" in e["name"] for e in L["entries"])


def test_fs_list_missing_path_is_400(client):
    assert client.get("/fs", params={"path": "Z:/nope/nope"}).status_code == 400


def test_fs_list_file_path_is_400(client, tmp_path):
    f = tmp_path / "x.yaml"
    f.write_text("a: 1")
    assert client.get("/fs", params={"path": str(f)}).status_code == 400


@requires_sample
def test_open_from_folder_migrates(client, tmp_path):
    import shutil
    import yaml

    # Exercise the mutating endpoint in pytest's local temporary directory,
    # while still using the real reorganized dataset as its source fixture.
    sample = tmp_path / SAMPLE_DIR.name
    sample.mkdir()
    copied_yaml = sample / SAMPLE_YAML.name
    shutil.copy2(SAMPLE_YAML, copied_yaml)
    raw = yaml.safe_load(copied_yaml.read_text(encoding="utf-8"))
    image_name = raw["Mechanomics"]["reference_image"]["relative_image_path"]
    source_image = SAMPLE_DIR / image_name
    shutil.copy2(source_image, sample / image_name)
    if source_image.with_suffix(".json").exists():
        shutil.copy2(source_image.with_suffix(".json"), (sample / image_name).with_suffix(".json"))

    r = client.post("/projects/from-folder", json={"folder": str(sample)})
    assert r.status_code == 200
    body = r.json()
    assert body["sample_id"] == "Microrheology-c-d14-kj-2"
    assert body["n_sites"] == 200


@requires_sample
def test_open_project_directory_is_clean_400(client):
    r = client.post("/projects", json={"store_path": str(SAMPLE_DIR)})
    assert r.status_code == 400
    assert "not a mechscape store" in r.json()["detail"]
