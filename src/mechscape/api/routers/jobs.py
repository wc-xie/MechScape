from __future__ import annotations
from mechscape.api.context import _unkey, secrets
import asyncio
from fastapi import Depends, HTTPException, WebSocket


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/jobs/{job_id}", dependencies=[Depends(auth)])
    def job_status(key: str, job_id: str) -> dict:
        job = context.srv.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        return job.to_dict()

    context.job_status = job_status

    @app.get("/projects/{key}/jobs", dependencies=[Depends(auth)])
    def project_jobs(key: str) -> list[dict]:
        context.srv.get_store(_unkey(key))
        return [
            job.to_dict() for job in reversed(list(context.srv.jobs.values())) if job.project == key
        ]

    context.project_jobs = project_jobs

    @app.delete("/projects/{key}/jobs/{job_id}", dependencies=[Depends(auth)])
    def cancel_job(key: str, job_id: str) -> dict:
        job = context.srv.jobs.get(job_id)
        if not job or job.project != key:
            raise HTTPException(404, "no such job")
        if job.status not in ("queued", "running"):
            return job.to_dict()
        job.cancel_requested = True
        job.emit(message=f"cancellation requested for {job.stage}")
        return job.to_dict()

    context.cancel_job = cancel_job

    @app.websocket("/projects/{key}/jobs/{job_id}/ws")
    async def job_ws(ws: WebSocket, key: str, job_id: str) -> None:
        bearer = ws.headers.get("authorization", "")
        query_token = ws.query_params.get("token", "")
        cookie_token = ws.cookies.get("mechscape_session", "")
        authenticated = (
            secrets.compare_digest(bearer, f"Bearer {app.state.token}")
            or bool(query_token and secrets.compare_digest(query_token, app.state.token))
            or bool(cookie_token and secrets.compare_digest(cookie_token, app.state.token))
        )
        if not authenticated:
            await ws.close(code=4401, reason="bad or missing token")
            return
        await ws.accept()
        job = context.srv.jobs.get(job_id)
        if not job:
            await ws.send_json({"error": "no such job"})
            await ws.close()
            return
        await ws.send_json(job.to_dict())
        while job.status in ("queued", "running"):
            try:
                event = await asyncio.wait_for(job._queue.get(), timeout=30)
                await ws.send_json(event)
            except asyncio.TimeoutError:
                await ws.send_json({"heartbeat": True})
        await ws.send_json(job.to_dict())
        await ws.close()

    context.job_ws = job_ws
