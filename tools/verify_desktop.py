"""Exercise the actual bundled service; never print the private service credential."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from anndata import AnnData
from mechscape import Project, Pipeline, __version__
from mechscape.models import Parameters, ResultBundle, SelectionGroup
from mechscape.io.locking import ProjectLease
from mechscape.io.transactions import ProjectTransaction, active_transaction
from mechscape.io.workspace import load_workspace, save_workspace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resources",
        type=Path,
        required=True,
        help="Packaged app Resources directory containing web/ and sidecar/",
    )
    parser.add_argument(
        "--output", type=Path, help="Parent directory for a new disposable validation fixture"
    )
    args = parser.parse_args()
    resources = args.resources.resolve()
    executable = (
        resources
        / "sidecar/mechscape-server"
        / ("mechscape-server.exe" if os.name == "nt" else "mechscape-server")
    )
    if not executable.is_file():
        parser.error("No bundled service found under the resources directory")
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="mechscape-frozen-", dir=args.output)).resolve()
    validate(resources, executable, output)


def validate(resources, executable, output):

    def summarize(inputs, parameters, context):
        table = context.project.to_anndata()
        return ResultBundle(
            values={"n": table.n_obs},
            tables={"summary": [{"mean": float(np.mean(table.X))}]},
            units={"mean": "Pa"},
        )

    with Project.create(output / "sample", sample_id="Frozen SDK validation") as project:
        data = AnnData(
            np.array([[1.0, 2.0], [2.0, 4.0], [4.0, 3.0], [8.0, 9.0]]),
            obs=pd.DataFrame(
                {"niche_id": ["n0", "n1", "n2", "n3"]}, index=["n0", "n1", "n2", "n3"]
            ),
            var=pd.DataFrame(
                {"quantity": ["E", "A"], "unit": ["Pa", "N"]}, index=["E", "adhesion"]
            ),
            obsm={"spatial": np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])},
        )
        project._store().put_table(data)
        project.operations.register("validation.summary", "1.0", Parameters, summarize)
        project.run(Pipeline("Saved custom workflow").add("validation.summary", id="summary"))
        fixture = project.path

    results = {"fixture": str(fixture), "version": __version__, "phases": []}

    def phase(number):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        token = secrets.token_urlsafe(32)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        env = {
            **os.environ,
            "MECHSCAPE_PARENT_PIPE": "1",
            "MECHSCAPE_PARENT_PID": str(os.getpid()),
            "MECHSCAPE_WEB_DIST": str(resources / "web"),
            "MECHSCAPE_PLUGIN_HOME": str(output / "plugins"),
            "MPLCONFIGDIR": str(output / "matplotlib"),
            "NUMBA_CACHE_DIR": str(output / "numba"),
        }
        for name in [
            "PYTHONPATH",
            "PYTHONHOME",
            "VITE_DEV_SERVER_URL",
            "VITE_MECHSCAPE_TOKEN",
        ]:
            env.pop(name, None)

        def request(route, body=None, method=None, authorized=True):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{route}",
                data=json.dumps(body).encode() if body is not None else None,
                method=method or ("POST" if body is not None else "GET"),
                headers={
                    "Content-Type": "application/json",
                    **({"Authorization": "Bearer " + token} if authorized else {}),
                },
            )
            with opener.open(req, timeout=90) as response:
                content = response.read()
                return (
                    json.loads(content)
                    if "application/json" in response.headers.get("Content-Type", "")
                    else content
                )

        def denied(code, route, body=None, method=None, authorized=True):
            try:
                request(route, body, method, authorized)
            except urllib.error.HTTPError as error:
                assert error.code == code, (route, error.code)
                return json.loads(error.read())
            raise AssertionError(f"{route} accepted an invalid request")

        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen(
                [str(executable), "--port", str(port), "--token", token],
                cwd=resources,
                stdin=subprocess.DEVNULL if os.name == "nt" else subprocess.PIPE,
                stdout=log,
                stderr=log,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            try:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    try:
                        assert request("/")["version"] == __version__
                        break
                    except OSError:
                        if process.poll() is not None:
                            log.seek(0)
                            text = log.read().decode(errors="replace").replace(token, "<redacted>")
                            (output / f"phase-{number}-failure.log").write_text(text)
                            raise RuntimeError(
                                "Frozen sidecar exited; sanitized failure log retained"
                            )
                        time.sleep(0.5)
                else:
                    raise RuntimeError("Frozen sidecar did not become ready")
                html = request("/app/index.html").decode()
                asset = re.search(r'src="([^\"]+\.js)"', html).group(1).removeprefix("./")
                javascript = request("/app/" + asset)
                assert javascript == (resources / "web" / asset).read_bytes()
                for name in [
                    "Restore interrupted project",
                    "Recorded Python workflows",
                    "Saved Python analysis",
                ]:
                    assert name.encode() in javascript, name
                if number == 2:
                    blocked = denied(409, "/projects", {"store_path": str(fixture.parent)})
                    assert blocked["code"] == "RecoveryRequiredError"
                    assert request("/projects/recover", {"path": str(fixture.parent)})["recovered"]
                summary = request("/projects", {"store_path": str(fixture.parent)})
                assert summary["n_sites"] == 4
                prefix = "/projects/" + summary["key"]
                with ThreadPoolExecutor(max_workers=4) as readers:
                    list(
                        readers.map(request, [prefix, prefix + "/workspace", prefix + "/runs"] * 2)
                    )
                assert request("/plugins")["sandbox"]["available"] is False
                assert request("/capabilities")["custom_python_over_http"] is False
                denied(401, prefix + "/runs", authorized=False)
                runs = request(prefix + "/runs")
                assert any(
                    run["operation"] == "validation.summary" and run["operation_version"] == "1.0"
                    for run in runs
                )
                denied(
                    422, prefix + "/runs", {"operation": "validation.summary", "background": False}
                )
                annotations = request(prefix + "/annotations")
                if number == 1:
                    pca = request(
                        prefix + "/runs",
                        {
                            "operation": "analysis.pca",
                            "background": False,
                            "parameters": {
                                "channels": ["E", "adhesion"],
                                "quality": ["not_assessed"],
                                "missing_policy": "complete_cases",
                                "seed": 7,
                            },
                        },
                    )
                    assert pca["status"] == "done" and len(pca["result"]["result"]["scores"]) == 4
                    query = request(
                        prefix + "/runs",
                        {
                            "operation": "project.query",
                            "background": False,
                            "parameters": {"channels": ["E"], "limit": 2},
                        },
                    )
                    assert query["result"]["total"] == 4 and len(query["result"]["rows"]) == 2
                    roi = {
                        "id": "frozen-roi",
                        "name": "Frozen ROI",
                        "kind": "polygon",
                        "frame": "stage_um",
                        "points": [[0, 0], [1, 0], [1, 1], [0, 1]],
                    }
                    saved = request(
                        prefix + "/annotations", {"revision": 0, "annotations": [roi]}, "PUT"
                    )
                    assert saved["revision"] == 1
                    denied(409, prefix + "/annotations", {"revision": 0, "annotations": []}, "PUT")
                    invalid = {**roi, "points": [[0, 0], [1, 1], [0, 1], [1, 0]]}
                    denied(
                        400,
                        prefix + "/annotations",
                        {"revision": 1, "annotations": [invalid]},
                        "PUT",
                    )
                    for format in ["csv", "parquet", "png", "svg", "snapshot"]:
                        export_path = output / (
                            "export." + ("mscape" if format == "snapshot" else format)
                        )
                        exported = request(
                            prefix + "/runs",
                            {
                                "operation": "project.export",
                                "background": False,
                                "parameters": {
                                    "format": format,
                                    "output": str(export_path),
                                    "channel": "E",
                                },
                            },
                        )
                        assert exported["status"] == "done" and export_path.stat().st_size > 0
                    with ZipFile(output / "export.mscape") as archive:
                        assert any(name.startswith("sdk/runs/") for name in archive.namelist())
                        assert not any(
                            name.endswith((".py", ".whl", ".exe", ".dylib"))
                            for name in archive.namelist()
                        )
                else:
                    assert (
                        annotations["revision"] == 1
                        and annotations["annotations"][0]["name"] == "Frozen ROI"
                    )
                    workspace = request(prefix + "/workspace")
                    assert not any(group["name"] == "Unfinished" for group in workspace["groups"])
                    assert any(
                        run["operation"] == "analysis.pca" and run["status"] == "done"
                        for run in runs
                    )
                results["phases"].append(
                    {
                        "phase": number,
                        "ready": True,
                        "read_auth_enforced": True,
                        "third_party_execution_disabled": True,
                        "saved_sdk_results_readable": True,
                        "renderer_sha256": hashlib.sha256(javascript).hexdigest(),
                        "restart_and_recovery": number == 2,
                    }
                )
            except BaseException:
                log.seek(0)
                failure = log.read().decode(errors="replace").replace(token, "<redacted>")
                (output / f"phase-{number}-failure.log").write_text(failure)
                raise
            finally:
                if process.stdin:
                    process.stdin.close()
                # Windows watches this verifier's PID, which remains alive for
                # phase two. Match Electron's explicit service shutdown here.
                if os.name == "nt" and process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                results["processes_closed"] = process.poll() is not None

    phase(1)
    # Simulate an interrupted metadata write between complete service lifecycles.
    with ProjectLease(fixture):
        transaction = ProjectTransaction(fixture)
        transaction.__enter__()
        document = load_workspace(fixture)
        document.groups.append(SelectionGroup(name="Unfinished"))
        save_workspace(fixture, document)
    active_transaction.set(None)
    phase(2)
    (output / "frozen-results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
