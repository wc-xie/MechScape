"""The HTTP adapter and Python SDK use the same execution and data contracts."""

import base64
import json
import time
from fastapi.testclient import TestClient
from mechscape.api.app import create_app
from mechscape import Project
from mechscape.io.workspace import load_workspace
from .test_sdk import project as project


def key(path):
    return base64.urlsafe_b64encode(str(path).encode()).decode().rstrip("=")


def test_analysis_sdk_http_and_cli_parity(project, tmp_path):
    params = dict(
        channels=["E", "adhesion"],
        quality=["not_assessed"],
        missing_policy="complete_cases",
        seed=17,
    )
    sdk = project.run("analysis.pca", params)
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        endpoint = "/projects/" + key(project.path)
        response = client.post(
            endpoint + "/runs",
            json=dict(operation="analysis.pca", parameters=params, background=False),
        )
        assert response.status_code == 200, response.text
        assert response.json()["result"]["result"] == sdk.result["result"]
        assert client.get(endpoint + "/runs").status_code == 200
        assert client.get("/capabilities").json()["custom_python_over_http"] is False
        bad = client.post(
            endpoint + "/runs", json=dict(operation="lab.not_registered", background=False)
        )
        assert bad.status_code == 422
    # The command-line recipe path is the same SDK pipeline runner.
    recipe = tmp_path / "analysis.yaml"
    recipe.write_text(
        json.dumps(dict(steps=[dict(id="pca", operation="analysis.pca", parameters=params)]))
    )
    from typer.testing import CliRunner
    from mechscape.cli import app

    command = CliRunner().invoke(app, ["execute", str(project.path), str(recipe)])
    assert command.exit_code == 0, (command.output, command.exception)
    with Project.open(project.path):
        assert load_workspace(project.path).analyses[-1].result == sdk.result["result"]


def test_runtime_jobs_feed_existing_job_center(project):
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        endpoint = "/projects/" + key(project.path)
        response = client.post(
            endpoint + "/runs",
            json=dict(
                operation="analysis.pca",
                parameters=dict(channels=["E", "adhesion"], quality=["not_assessed"]),
            ),
        )
        assert response.status_code == 200, response.text
        job = response.json()["job_id"]
        for _ in range(100):
            status = client.get(endpoint + "/jobs/" + job).json()
            if status["status"] not in {"running", "queued"}:
                break
            time.sleep(0.02)
        assert status["status"] == "done", status
        assert any(item["id"] == job for item in client.get(endpoint + "/jobs").json())


def test_read_only_http_cannot_execute_mutation(project):
    app = create_app(token="test")
    app.state.srv.read_only_paths.add(str(project.path))
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer test"
        response = client.post(
            "/projects/" + key(project.path) + "/runs",
            json=dict(operation="project.groups.save", parameters={"name": "denied"}),
        )
        assert response.status_code == 409
        assert not load_workspace(project.path).groups


def test_unauthenticated_requests_do_not_create_runtime(project, tmp_path):
    with TestClient(create_app(token="test")) as client:
        assert (
            client.post(
                "/projects/" + key(project.path) + "/runs",
                json=dict(operation="project.groups.save"),
            ).status_code
            == 401
        )


def test_parallel_renderer_reads_do_not_conflict(project):
    from concurrent.futures import ThreadPoolExecutor

    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        endpoint = "/projects/" + key(project.path)
        opened = client.post("/projects", json={"store_path": str(project.path)})
        assert opened.status_code == 200, opened.text
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(
                pool.map(
                    client.get, [endpoint + suffix for suffix in ["", "/workspace", "/runs"] * 4]
                )
            )
        assert all(response.status_code == 200 for response in responses), [
            (response.status_code, response.text[:180]) for response in responses
        ]
