"""Typed SDK/runtime transport. Arbitrary Python registration is never exposed."""

from __future__ import annotations
from mechscape.api.context import _key, _unkey
import asyncio
import time
from typing import Any
from fastapi import Depends, HTTPException
from pydantic import Field
from mechscape.models.execution import Parameters, PipelineDocument, RunRecord, Candidate
from mechscape.application.project import Project
from mechscape.application.pipeline import Pipeline


class OperationRequest(Parameters):
    operation: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    background: bool = True


class RunTicket(Parameters):
    job_id: str
    run_id: str


class PreviewRequest(Parameters):
    parameters: dict[str, Any] = Field(default_factory=dict)


class CommitRequest(Parameters):
    expected_revision: str | None = None


class RuntimeJob:
    """Compatibility view for the existing desktop job center and WebSocket."""

    def __init__(self, handle, key, stage):
        self.handle, self.project, self.stage = handle, key, stage
        self.id = handle.id
        self.started = time.time()
        self._queue = asyncio.Queue()

    @property
    def status(self):
        return self.handle.status

    @property
    def cancel_requested(self):
        return self.handle._cancel.is_set()

    @cancel_requested.setter
    def cancel_requested(self, value):
        if value:
            self.handle.cancel()

    def emit(self, **event):
        self._queue.put_nowait(
            {"job": self.id, "stage": self.stage, "status": self.status, **event}
        )

    def to_dict(self):
        record = self.handle._record
        return dict(
            id=self.id,
            project=self.project,
            stage=self.stage,
            status=self.status,
            metrics=record.result,
            error=record.error,
            cancel_requested=self.cancel_requested,
            seconds=round(time.time() - self.started, 2),
        )


def register_routes(app, context):
    auth = context.auth

    @app.post("/projects/recover", dependencies=[Depends(auth)])
    async def recover_path(body: dict):
        path = str(body.get("path", "")).strip()
        if not path:
            raise HTTPException(422, "Project path is required")
        with Project.open(path, mode="r+") as p:
            context.writable(_key(p.path))
            restored = await asyncio.to_thread(p.recover)
            context.srv.stores.pop(str(p.path), None)
            return dict(recovered=restored, path=str(p.path))

    def project(key, write=False):
        path = _unkey(key)
        if write:
            context.writable(key)
        return Project.open(path, mode="r+" if write else "r")

    @app.get("/capabilities", dependencies=[Depends(auth)])
    def capabilities():
        from mechscape import __version__
        from mechscape.application.builtins import catalog

        return dict(
            version=__version__,
            api_version="1.0",
            pipeline_schema="1.0",
            operations=catalog().list(),
            custom_python_over_http=False,
        )

    @app.get("/projects/{key}/operations", dependencies=[Depends(auth)])
    def operations(key: str):
        with project(key) as p:
            return p.operations.list()

    @app.get("/projects/{key}/runs", response_model=list[RunRecord], dependencies=[Depends(auth)])
    def runs(key: str):
        with project(key) as p:
            return p.results

    @app.post(
        "/projects/{key}/runs", response_model=RunRecord | RunTicket, dependencies=[Depends(auth)]
    )
    async def run(key: str, body: OperationRequest):
        with project(key) as reader:
            spec = reader.operations.get(body.operation)
        p = project(key, write=spec.mutates)
        if not body.background:
            try:
                return await asyncio.to_thread(
                    p.run, body.operation, body.parameters, inputs=body.inputs
                )
            finally:
                p.close()
        loop = asyncio.get_running_loop()
        holder = {}

        def report(event):
            def update():
                if "job" in holder:
                    holder["job"].emit(**event.model_dump(exclude={"job_id", "status"}))

            loop.call_soon_threadsafe(update)

        try:
            handle = p.submit(body.operation, body.parameters, inputs=body.inputs, callback=report)
        except BaseException:
            p.close()
            raise
        job = RuntimeJob(handle, key, body.operation)
        holder["job"] = job
        context.srv.jobs[job.id] = job
        handle._future.add_done_callback(lambda _: p.close())
        return RunTicket(job_id=job.id, run_id=job.id)

    @app.post(
        "/projects/{key}/operations/{operation}/preview",
        response_model=Candidate,
        dependencies=[Depends(auth)],
    )
    async def preview(key: str, operation: str, body: PreviewRequest):
        # Retaining a preview requires an editable session, but never activates it.
        with project(key, write=True) as p:
            return await asyncio.to_thread(p.preview, operation, body.parameters)

    @app.post(
        "/projects/{key}/operations/candidates/{candidate_id}/commit",
        response_model=RunRecord,
        dependencies=[Depends(auth)],
    )
    async def commit(key: str, candidate_id: str, body: CommitRequest):
        with project(key, write=True) as p:
            return await asyncio.to_thread(
                p.commit, candidate_id, expected_revision=body.expected_revision
            )

    @app.post("/projects/{key}/pipelines", response_model=RunRecord, dependencies=[Depends(auth)])
    async def pipeline(key: str, body: PipelineDocument):
        with project(key, write=True) as p:
            return await asyncio.to_thread(p.run, Pipeline(document=body.model_dump()))

    @app.get("/projects/{key}/recovery", dependencies=[Depends(auth)])
    def recovery_status(key: str):
        with project(key) as p:
            return dict(required=p.needs_recovery)

    @app.post("/projects/{key}/recovery", dependencies=[Depends(auth)])
    async def recover(key: str):
        with project(key, write=True) as p:
            return dict(recovered=await asyncio.to_thread(p.recover))
