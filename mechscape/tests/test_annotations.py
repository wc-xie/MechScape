import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace
from mechscape.server.app import create_app
from mechscape.server.contracts import AnnotationDocument, SpatialAnnotation, WorkspaceDocument


def roi(**changes):
    return {"id": "roi-1", "name": "Stroma", "color": "#d98b39", "kind": "polygon",
            "frame": "stage_um", "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
            "layer_ids": ["mechanomics", "st_example"], **changes}


@pytest.mark.parametrize("changes", [
    {"name": "  "}, {"color": "url(bad)"}, {"points": [[0, 0], [1, 1]]},
    {"points": [[0, 0], [1, 1], [2, 2]]},
    {"points": [[0, 0], [10, 10], [0, 10], [10, 0]]},
    {"points": [[float("nan"), 0], [1, 0], [1, 1]]},
    {"points": [[float("inf"), 0], [1, 0], [1, 1]]},
    {"kind": "point"}, {"frame": "screen_pixels"}, {"frame": "source:"}, {"id": "../escape"},
    {"layer_ids": ["mechanomics", "mechanomics"]}, {"layer_ids": ["../bad"]},
])
def test_invalid_annotations_rejected(changes):
    with pytest.raises(ValidationError):
        SpatialAnnotation.model_validate(roi(**changes))


def test_contract_defaults_and_source_frames():
    assert WorkspaceDocument.model_validate({"schema_version": "1.2"}).annotations == []
    assert SpatialAnnotation.model_validate(roi(kind="point", points=[[2, -3]], frame="source:st_123")).points == [(2, -3)]
    with pytest.raises(ValidationError, match="unique"):
        AnnotationDocument.model_validate({"annotations": [roi(), roi()]})


def test_annotation_crud_revision_reopen_and_snapshot(tmp_path):
    from mechscape.io.snapshot import create_snapshot, extract_snapshot
    store = MechStore.create(tmp_path / "annotations.mscape.zarr", "Annotations")
    app = create_app(token="annotations-test")
    with TestClient(app) as client:
        assert client.put("/projects/not-authorized/annotations", json={}).status_code == 401
        client.headers["Authorization"] = "Bearer annotations-test"
        opened = client.post("/projects", json={"store_path": str(store.path)}).json()
        route = f"/projects/{opened['key']}/annotations"
        assert client.get(route).json() == {"revision": 0, "annotations": []}
        saved = client.put(route, json={"revision": 0, "annotations": [roi()]}).json()
        assert saved["revision"] == 1
        assert load_workspace(store.path).annotations[0].name == "Stroma"
        assert client.put(route, json={"revision": 0, "annotations": []}).status_code == 409
        assert client.put(route, json={"revision": 1, "annotations": [roi(points=[[1, 1]])]}).status_code == 400
        # Other workspace writers retain annotations.
        client.put(f"/projects/{opened['key']}/workspace/view", json={"channel": "height"}).raise_for_status()
        assert client.get(route).json() == saved
        edited = client.put(route, json={"revision": 1, "annotations": [roi(name="Tumour", locked=True, visible=False)]}).json()
        assert edited["revision"] == 2
        app.state.srv.read_only_paths.add(str(store.path.resolve()))
        assert client.put(route, json={"revision": 2, "annotations": []}).status_code == 409
        assert client.get(route).status_code == 200
        app.state.srv.read_only_paths.clear()
        # Undo/redo transactions use the same revisioned endpoint.
        assert client.put(route, json={"revision": 2, "annotations": []}).json()["revision"] == 3
        assert client.put(route, json={"revision": 3, "annotations": saved["annotations"]}).json()["revision"] == 4
    snapshot = create_snapshot(store, tmp_path / "annotations.mscape", compact=True)
    restored = extract_snapshot(snapshot, tmp_path / "restored")
    document = load_workspace(restored)
    assert document.annotation_revision == 4
    assert document.annotations[0].name == "Stroma"
