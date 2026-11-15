from __future__ import annotations
from mechscape.api.context import _unkey
import asyncio
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/analyses", dependencies=[Depends(auth)])
    def list_analyses(key: str) -> list[dict]:
        store = context.srv.get_store(_unkey(key))
        return [item.model_dump() for item in context.document_for(store).analyses]

    context.list_analyses = list_analyses

    @app.post("/projects/{key}/analyses", dependencies=[Depends(auth)])
    async def create_analysis(key: str, body: dict) -> dict:
        from mechscape.models.project import AnalysisRequest, AnalysisRun
        from mechscape.application.analysis_inputs import prepare_inputs, save_input_snapshot

        context.writable(key)
        path = _unkey(key)
        store = context.srv.get_store(path)
        try:
            request = AnalysisRequest.model_validate(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if request.kind not in {
            "group_compare",
            "correlation",
            "pca",
            "cluster",
            "moran",
            "variogram",
        }:
            raise HTTPException(409, "this analysis requires an OS-sandboxed plugin worker")
        document = context.document_for(store)
        try:
            (input_table, frozen_request, frozen_groups, input_snapshot) = prepare_inputs(
                store, request, document.groups
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        run = AnalysisRun(
            kind=request.kind,
            name=request.name.strip() or request.kind.replace("_", " ").title(),
            status="queued",
            channels=frozen_request.channels,
            group_ids=request.group_ids,
            params=request.params,
            seed=request.seed,
            input_snapshot=input_snapshot,
        )
        try:
            run.input_snapshot["values_path"] = save_input_snapshot(
                store, run.id, input_table, input_snapshot
            )
        except (OSError, ValueError) as exc:
            raise HTTPException(400, f"Cannot retain analysis inputs: {exc}") from exc
        document.analyses.append(run)
        context.save_document(store, document)
        job = context.srv.new_job(key, f"analysis:{request.kind}")

        async def _work() -> None:
            from mechscape.application.services import compute_guided

            job.status = "running"
            job.emit(message=f"{run.name} started")
            try:
                asyncio.get_running_loop()
                result = await asyncio.to_thread(
                    lambda: compute_guided(input_table, frozen_request, frozen_groups)
                )
                latest = context.document_for(store)
                for item in latest.analyses:
                    if item.id == run.id:
                        item.status = "cancelled" if job.cancel_requested else "done"
                        item.result = {} if job.cancel_requested else result
                context.save_document(store, latest)
                job.status = "cancelled" if job.cancel_requested else "done"
                job.metrics = {"analysis_id": run.id, "result": result}
            except Exception as exc:
                import traceback

                latest = context.document_for(store)
                for item in latest.analyses:
                    if item.id == run.id:
                        item.status = "failed"
                        item.error = f"{type(exc).__name__}: {exc}"
                context.save_document(store, latest)
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"{run.name} {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id, "analysis_id": run.id}

    context.create_analysis = create_analysis
