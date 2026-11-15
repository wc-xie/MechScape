"""Public workflows, isolation, provenance, and interruption semantics."""

import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import numpy as np
import pandas as pd
from anndata import AnnData
import pytest

from mechscape import Project, Pipeline
from mechscape.errors import (
    ReadOnlyError,
    ConflictError,
    OperationUnavailableError,
    CancelledError,
    RecoveryRequiredError,
)
from mechscape.models import ResultBundle, Parameters
from mechscape.io.locking import ProjectLease, runtime_path
from mechscape.io.workspace import load_workspace


class Scale(Parameters):
    factor: float = 2


def double(inputs, parameters, context):
    return ResultBundle(
        values={
            "value": inputs.get("source", {}).get("values", {}).get("value", 3) * parameters.factor
        }
    )


@pytest.fixture
def project(tmp_path):
    with Project.create(tmp_path / "sample", sample_id="synthetic") as project:
        table = AnnData(
            np.array([[1.0, 2.0], [2.0, 4.0], [4.0, 3.0], [8.0, 9.0]]),
            obs=pd.DataFrame(
                {"niche_id": ["n0", "n1", "n2", "n3"]}, index=["n0", "n1", "n2", "n3"]
            ),
            var=pd.DataFrame(
                {"quantity": ["E", "A"], "unit": ["Pa", "N"]}, index=["E", "adhesion"]
            ),
            obsm={"spatial": np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])},
        )
        project._store().put_table(table)
        yield project


def test_open_query_analysis_and_detached_anndata(project):
    with Project.open(project.path.parent) as reader:
        page = reader.query(channels=["E"], limit=2)
        assert page["total"] == 4
        assert [row["E"] for row in page["rows"]] == [1, 2]
        detached = reader.to_anndata()
        detached.X[:] = 0
        assert reader.query(channels=["E"])["rows"][0]["E"] == 1
        with pytest.raises(ReadOnlyError):
            reader.run("project.groups.save", {"name": "A"})
    record = project.run(
        "project.analyze",
        {
            "kind": "pca",
            "channels": ["E", "adhesion"],
            "missing_policy": "complete_cases",
            "quality": ["not_assessed"],
        },
    )
    assert record.status == "done"
    assert len(record.result["result"]["scores"]) == 4
    assert load_workspace(project.path).analyses[-1].id == record.result["id"]
    assert record.provenance["environment"]["mechscape"] == "0.2.0"


def test_custom_pipeline_results_reopen_in_gui(project, tmp_path):
    project.operations.register("lab.double", "1", Scale, double)
    project.operations.register("lab.again", "1", Scale, double, inputs=["source"])
    pipeline = (
        Pipeline("custom")
        .add("lab.double", id="one")
        .add("lab.again", id="two", inputs={"source": {"step": "one"}})
    )
    recipe = pipeline.save(tmp_path / "pipeline.yaml", project=project)
    result = project.run(Pipeline.load(recipe))
    assert result.result["steps"]["two"]["result"]["values"]["value"] == 12
    assert load_workspace(project.path).analyses[-1].result["values"]["value"] == 12
    with Project.open(project.path, mode="r+") as fresh:
        assert any(r.id == result.id for r in fresh.results)
        with pytest.raises(OperationUnavailableError):
            fresh.run(Pipeline.load(recipe))
    assert "!!python" not in recipe.read_text()


def test_graph_validation_happens_before_any_step(project):
    project.operations.register("lab.double", "1", Scale, double)
    pipeline = (
        Pipeline().add("lab.double", id="one").add("missing.operation", id="two", after=["one"])
    )
    with pytest.raises(OperationUnavailableError):
        project.run(pipeline)
    assert not project.results
    with pytest.raises(ValueError):
        Pipeline(document={"steps": [{"id": "one", "operation": "lab.double", "after": ["one"]}]})


def test_cancelled_custom_step_never_publishes(project):
    ready = threading.Event()

    def slow(inputs, params, context):
        ready.set()
        while True:
            context.check_cancelled()
            time.sleep(0.01)

    project.operations.register("lab.slow", "1", Parameters, slow)
    handle = project.submit("lab.slow")
    assert ready.wait(10)
    handle.cancel()
    with pytest.raises(CancelledError):
        handle.wait(10)
    assert handle.status == "cancelled"
    assert not load_workspace(project.path).analyses
    assert handle.events()[-1].status == "cancelled"


def test_cross_process_alias_writer_lock(project):
    code = "from mechscape.io.locking import ProjectLease; import sys;\nwith ProjectLease(sys.argv[1]): pass"
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    with ProjectLease(project.path):
        proc = subprocess.run(
            [sys.executable, "-c", code, str(project.path)],
            env=environment,
            capture_output=True,
            text=True,
        )
        assert proc.returncode != 0 and "ProjectBusyError" in proc.stderr
    proc = subprocess.run(
        [sys.executable, "-c", code, str(project.path)],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_failed_step_rolls_back_workspace(project):
    def fail(inputs, p, context):
        from mechscape.io.workspace import save_workspace
        from mechscape.models import SelectionGroup

        doc = load_workspace(context.store.path)
        doc.groups.append(SelectionGroup(name="uncommitted"))
        save_workspace(context.store.path, doc)
        raise RuntimeError("expected")

    project.operations.register("lab.fail", "1", Parameters, fail)
    with pytest.raises(RuntimeError, match="expected"):
        project.run("lab.fail")
    assert not load_workspace(project.path).groups
    assert project.results[-1].status == "failed"
    assert not project.needs_recovery


def test_annotation_compare_and_swap(project):
    annotation = dict(
        id="roi", name="ROI", kind="polygon", frame="stage_um", points=[[0, 0], [1, 0], [1, 1]]
    )
    first = project.run("project.annotations.save", dict(revision=0, annotations=[annotation]))
    assert first.result["revision"] == 1
    with pytest.raises(ConflictError):
        project.run("project.annotations.save", dict(revision=0, annotations=[]))
    assert load_workspace(project.path).annotations[0].id == "roi"


def test_checkpoint_resume_and_stale_resume(project):
    attempts = []

    def retry(inputs, p, context):
        attempts.append(1)
        if len(attempts) == 1:
            raise ValueError("retry")
        return ResultBundle(values={"value": 1})

    project.operations.register("lab.double", "1", Scale, double)
    project.operations.register("lab.retry", "1", Parameters, retry)
    pipeline = (
        Pipeline().add("lab.double", id="first").add("lab.retry", id="retry", after=["first"])
    )
    with pytest.raises(ValueError, match="retry"):
        project.run(pipeline)
    checkpoint = next((runtime_path(project.path) / "pipelines").glob("*.json"))
    result = project.run(pipeline, resume=checkpoint.stem)
    assert result.status == "done"
    assert len([a for a in load_workspace(project.path).analyses if a.kind == "lab.double"]) == 1
    project.run("project.groups.save", {"name": "new input"})
    with pytest.raises(ConflictError):
        project.run(pipeline, resume=checkpoint.stem)


def test_interrupted_journal_blocks_reads_and_recovers(project):
    from mechscape.io.transactions import ProjectTransaction
    from mechscape.io.workspace import save_workspace
    from mechscape.models import SelectionGroup

    with ProjectLease(project.path):
        transaction = ProjectTransaction(project.path)
        transaction.__enter__()
        doc = load_workspace(project.path)
        doc.groups.append(SelectionGroup(name="incomplete"))
        save_workspace(project.path, doc)
    from mechscape.io.transactions import active_transaction

    active_transaction.set(None)  # A reopened process has no owner context.
    with Project.open(project.path, mode="r+") as reopened:
        assert reopened.needs_recovery
        with pytest.raises(RecoveryRequiredError):
            reopened.query(channels=["E"])
        assert reopened.recover()
        assert not load_workspace(project.path).groups
        assert reopened.query(channels=["E"])["total"] == 4


def test_snapshot_retains_sdk_history_and_editable_copy(project, tmp_path):
    project.operations.register("lab.double", "1", Scale, double)
    run = project.run("lab.double")
    output = tmp_path / "portable.mscape"
    project.export(output, format="snapshot", compact=True)
    with Project.open(output) as snapshot:
        assert snapshot.read_only
        assert snapshot.summary.n_sites == 4
        assert any(item.id == run.id for item in snapshot.results)
        with pytest.raises(ReadOnlyError):
            snapshot.commit("0" * 16)
        with snapshot.create_editable_copy(tmp_path / "editable") as copy:
            assert any(item.id == run.id for item in copy.results)
            assert copy.query(channels=["E"])["total"] == 4


def test_cached_custom_result_pins_implementation_and_inputs(project):
    project.operations.register("lab.double", "1", Scale, double, cacheable=True)
    first = project.run("lab.double", cache=True)
    second = project.run("lab.double", cache=True)
    assert first.status == "done" and second.status == "skipped"
    assert second.provenance["reused_run_id"] == first.id
    project.run("project.groups.save", {"name": "changed inputs"})
    assert project.run("lab.double", cache=True).status == "done"


def test_microscopy_sdk_preview_commit_and_background_preview(project, tmp_path):
    import tifffile

    source = tmp_path / "example.ome.tiff"
    tifffile.imwrite(source, np.arange(64, dtype="uint16").reshape(8, 8), metadata={"axes": "YX"})
    imported = project.run("spatial.microscopy.import", {"source": str(source)})
    layer_id = imported.result["id"]
    assert any(layer.id == layer_id for layer in load_workspace(project.path).modality_layers)
    request = dict(layer_id=layer_id, method="manual", affine=[[1, 0, 10], [0, 1, 20], [0, 0, 1]])
    handle = project.submit("spatial.microscopy.register.preview", request)
    candidate = handle.wait(20).result
    assert candidate["result"]["affine"][0][2] == 10
    # Preview leaves the image registration inactive.
    assert not project._store().manifest["microscopy_catalog"]["layers"][0]["registered"]
    committed = project.commit(candidate["id"])
    assert committed.status == "done"
    assert project._store().manifest["microscopy_catalog"]["layers"][0]["registered"]
    stale = project.preview("spatial.microscopy.register", request)
    project.run("project.groups.save", {"name": "changed"})
    with pytest.raises(ConflictError):
        project.commit(stale)
