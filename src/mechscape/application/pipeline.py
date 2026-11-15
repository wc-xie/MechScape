"""Declarative graphs with explicit operation registration and resumable checkpoints."""

from __future__ import annotations
import json
from pathlib import Path
import threading
from pydantic import BaseModel
from mechscape.models.execution import PipelineDocument, PipelineStep, RunRecord
from mechscape.io.atomic import atomic_json
from mechscape.io.locking import ProjectLease, runtime_path
from mechscape.errors import ConflictError, CancelledError
from mechscape.application.runtime import digest, revision, environment, RunHandle, _executor
from mechscape.models.project import utc_now


class Pipeline:
    def __init__(self, name="Pipeline", *, document=None):
        self.document = (
            PipelineDocument.model_validate(document)
            if document is not None
            else PipelineDocument(name=name)
        )

    def add(self, operation, parameters=None, *, id=None, inputs=None, after=(), version=None):
        if isinstance(parameters, BaseModel):
            parameters = parameters.model_dump(mode="json")
        step = PipelineStep(
            id=id or f"step_{len(self.document.steps) + 1}",
            operation=operation,
            parameters=parameters or {},
            inputs=inputs or {},
            after=list(after),
            operation_version=version,
        )
        # Permit forward references while constructing; validate the complete graph before execution/export.
        self.document.steps.append(step)
        return self

    @classmethod
    def load(cls, path):
        import yaml

        path = Path(path)
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("Pipeline document exceeds 2 MB")
        return cls(document=yaml.safe_load(path.read_text()))

    @classmethod
    def from_project_config(cls, config):
        pipeline = cls(name=config.sample_id)
        previous = []
        for name in ["tilt_merge", "import_scans", "build_layer", "import_qi", "register"]:
            value = getattr(config, "registration" if name == "register" else name)
            if value is not None:
                pipeline.add("mechanomics." + name, value, id=name, after=previous)
                previous = [name]
        return pipeline

    def save(self, path, *, project=None):
        import yaml

        doc = (
            self._validated(project)[0]
            if project
            else PipelineDocument.model_validate(self.document.model_dump())
        )
        path = Path(path)
        if path.exists():
            raise FileExistsError(path)
        path.write_text(yaml.safe_dump(doc.model_dump(mode="json"), sort_keys=False))
        return path

    def _validated(self, project):
        doc = PipelineDocument.model_validate(self.document.model_dump())
        specs = {}
        for step in doc.steps:
            spec = project.operations.get(step.operation)
            if step.operation_version and step.operation_version != spec.version:
                raise ConflictError(
                    f"{step.operation} requires version {step.operation_version}; installed {spec.version}"
                )
            spec.parameters.model_validate(step.parameters)
            if set(step.inputs) != set(spec.inputs):
                raise ValueError(f"Invalid input ports for {step.id}")
            step.operation_version = spec.version
            specs[step.id] = spec
        for step in doc.steps:
            for ref in step.inputs.values():
                if ref.output not in specs[ref.step].outputs:
                    raise ValueError(f"Unknown output {ref.output}")
        return doc, specs

    def _run(
        self,
        project,
        *,
        callback=None,
        resume=None,
        cache=False,
        cancel=None,
        record=None,
        force=False,
        qc=True,
    ):
        doc, specs = self._validated(project)
        cancel = cancel or threading.Event()
        record = record or RunRecord(operation="project.pipeline", operation_version="1.0")
        record.parameters = doc.model_dump(mode="json")
        with ProjectLease(project.path):
            directory = runtime_path(project.path) / "pipelines"
            fingerprint = digest(
                dict(
                    document=doc.model_dump(mode="json"),
                    environment=environment(),
                    implementations={k: v.fingerprint for k, v in specs.items()},
                )
            )
            state = dict(
                id=record.id, fingerprint=fingerprint, completed={}, revision=revision(project.path)
            )
            if resume:
                import re

                if not re.fullmatch(r"[a-f0-9]{16}", resume):
                    raise ValueError("Invalid checkpoint ID")
                state = json.loads((directory / f"{resume}.json").read_text())
                if state["fingerprint"] != fingerprint or state["revision"] != revision(
                    project.path
                ):
                    raise ConflictError(
                        "Pipeline, implementations, environment, or project changed since checkpoint"
                    )
                record.id = state["id"]

            def persist():
                if not project.read_only:
                    atomic_json(directory / f"{record.id}.json", state)
                    atomic_json(
                        runtime_path(project.path) / "runs" / f"{record.id}.json",
                        record.model_dump(mode="json"),
                    )

            completed = state["completed"]
            record.status = "running"
            persist()
            try:
                while len(completed) < len(doc.steps):
                    ready = [
                        s
                        for s in doc.steps
                        if s.id not in completed
                        and set(s.after) <= completed.keys()
                        and all(r.step in completed for r in s.inputs.values())
                    ]
                    for step in ready:
                        if cancel.is_set():
                            raise CancelledError("Pipeline cancelled")
                        inputs = {
                            name: completed[ref.step]["result"]
                            if ref.output == "result"
                            else completed[ref.step]["result"][ref.output]
                            for name, ref in step.inputs.items()
                        }

                        # Synchronous runs serialize the project and share the same cancellation token through callbacks.
                        def progress(event):
                            if callback:
                                callback(event)
                            if cancel.is_set():
                                raise CancelledError("Pipeline cancelled")

                        from mechscape.application.runtime import execute

                        result = execute(
                            project,
                            step.operation,
                            step.parameters,
                            inputs=inputs,
                            callback=progress,
                            cache=cache,
                            cancel_event=cancel,
                            force=force,
                            qc=qc,
                        )
                        completed[step.id] = result.model_dump(mode="json")
                        state["revision"] = revision(project.path)
                        persist()
                record.status = "done"
                record.result = {"steps": completed}
            except BaseException as exc:
                record.status = (
                    "cancelled"
                    if isinstance(exc, (CancelledError, KeyboardInterrupt))
                    else "failed"
                )
                record.error = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                record.finished_at = utc_now()
                persist()
            return record

    def _submit(self, project, *, callback=None, cache=False):
        self._validated(project)
        record = RunRecord(operation="project.pipeline", operation_version="1.0")
        cancel = threading.Event()
        handle = RunHandle(record, cancel, [])

        def work():
            try:
                record.status = "running"

                def report(event):
                    handle._events.append(event)
                    if callback:
                        callback(event)

                result = self._run(
                    project, callback=report, cache=cache, cancel=cancel, record=record
                )
                handle._record = result
                return result
            except BaseException:
                record.status = "cancelled" if cancel.is_set() else "failed"
                raise

        handle._future = _executor.submit(work)
        return handle
