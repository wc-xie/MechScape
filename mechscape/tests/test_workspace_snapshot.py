"""Workspace persistence and portable snapshot checks."""

from __future__ import annotations

from types import SimpleNamespace
from zipfile import ZipFile

from mechscape.io.snapshot import create_snapshot, extract_snapshot
from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.server.contracts import PluginDependency, SelectionGroup, WorkspaceDocument


def test_workspace_round_trip(tmp_path) -> None:
    store_path = tmp_path / "sample.mscape-project" / "data.mscape.zarr"
    store_path.mkdir(parents=True)
    document = WorkspaceDocument(
        groups=[SelectionGroup(name="ROI 1", niche_ids=["a", "b"], note="reviewed")],
        view_state={"channel": "elasticity", "results_height": 240},
    )

    saved = save_workspace(store_path, document)
    restored = load_workspace(store_path)

    assert saved == store_path.parent / "workspace.json"
    assert restored == document


def test_workspace_legacy_schema_migrates_without_losing_groups(tmp_path) -> None:
    store_path = tmp_path / "legacy.mscape.zarr"
    store_path.mkdir()
    state = store_path.with_name("legacy.mscape.zarr.workspace.json")
    state.write_text('{"schema_version":"1.0","groups":[{"name":"ROI 1","niche_ids":["a"]}]}', encoding="utf-8")
    document = load_workspace(store_path)
    assert document.schema_version == "1.2"
    assert document.groups[0].niche_ids == ["a"]
    assert document.modality_layers == []


def test_compact_snapshot_round_trip(tmp_path) -> None:
    store_path = tmp_path / "source.mscape-project" / "data.mscape.zarr"
    store_path.mkdir(parents=True)
    (store_path / ".zgroup").write_text('{"zarr_format": 2}', encoding="utf-8")
    (store_path / "._.zgroup").write_bytes(b"apple-double")
    (store_path / "derived.bin").write_bytes(b"derived-data")
    save_workspace(store_path, WorkspaceDocument(
        view_state={"channel": "viscosity"},
        plugin_dependencies=[PluginDependency(id="org.example.plugin", version="1.0.0", sha256="abc")],
    ))
    store = SimpleNamespace(
        path=store_path,
        sample_id="sample-1",
        sdata=SimpleNamespace(tables={}),
    )

    snapshot = create_snapshot(store, tmp_path / "sample-1", compact=True)
    with ZipFile(snapshot) as archive:
        assert not any(part.startswith("._") for name in archive.namelist() for part in name.split("/"))
        assert b"org.example.plugin" in archive.read("snapshot.json")
    restored_store = extract_snapshot(snapshot, tmp_path / "restored.mscape-project")

    assert snapshot.suffix == ".mscape"
    assert (restored_store / "derived.bin").read_bytes() == b"derived-data"
    assert load_workspace(restored_store).view_state["channel"] == "viscosity"
