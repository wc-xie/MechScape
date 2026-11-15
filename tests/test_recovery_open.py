"""A legacy desktop open cannot expose an interrupted write."""

from fastapi.testclient import TestClient
from mechscape.api.app import create_app
from mechscape.io.locking import ProjectLease
from mechscape.io.transactions import ProjectTransaction, active_transaction
from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.models import SelectionGroup
from .test_sdk import project as project
from .test_sdk_api import key


def test_legacy_open_blocks_interruption_and_desktop_can_restore(project):
    with ProjectLease(project.path):
        transaction = ProjectTransaction(project.path)
        transaction.__enter__()
        document = load_workspace(project.path)
        document.groups.append(SelectionGroup(name="Unfinished"))
        save_workspace(project.path, document)
    active_transaction.set(None)
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        assert client.post('/projects/recover',json={}).status_code==422
        response = client.post("/projects", json={"store_path": str(project.path.parent)})
        assert response.status_code == 409, response.text
        assert response.json()["code"] == "RecoveryRequiredError"
        assert response.json()["project_path"] == str(project.path)
        blocked = client.get("/projects/" + key(project.path) + "/workspace")
        assert blocked.status_code == 409 and blocked.json()["code"] == "RecoveryRequiredError"
        response = client.post("/projects/recover", json={"path": str(project.path.parent)})
        assert response.status_code == 200, response.text
        assert response.json()["recovered"]
        opened = client.post("/projects", json={"store_path": str(project.path.parent)})
        assert opened.status_code == 200 and opened.json()["n_sites"] == 4
        assert not load_workspace(project.path).groups


def test_malformed_journal_cannot_remove_outside_directory(project, tmp_path):
    import json
    from mechscape.io.locking import runtime_path
    from mechscape.errors import RecoveryRequiredError
    import pytest

    external = tmp_path / "outside"
    external.mkdir()
    (external / "keep.txt").write_text("preserve")
    journal = runtime_path(project.path) / "transaction.json"
    journal.parent.mkdir(exist_ok=True)
    journal.write_text(
        json.dumps(
            dict(backup=str(external), phase="preparing", scope="store", workspace_existed=False)
        )
    )
    with pytest.raises(RecoveryRequiredError):
        project.recover()
    assert (external / "keep.txt").read_text() == "preserve"
    journal.unlink()
