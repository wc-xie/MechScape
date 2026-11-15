from __future__ import annotations
from mechscape.api.context import _unkey
import asyncio
from typing import Optional
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/curves/{site_id}", dependencies=[Depends(auth)])
    def curves(
        key: str,
        site_id: str,
        curve_index: Optional[int] = None,
        include_preprocessing: bool = True,
    ) -> dict:
        from mechscape.io.curves import curve_bundle

        try:
            return curve_bundle(
                context.srv.get_store(_unkey(key)),
                site_id,
                curve_index,
                include_preprocessing=include_preprocessing,
            ).model_dump()
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.curves = curves

    @app.get("/projects/{key}/fits", dependencies=[Depends(auth)])
    def list_fits(key: str, site_id: str = "") -> list[dict]:
        store = context.srv.get_store(_unkey(key))
        fits = context.document_for(store).fits
        if site_id:
            fits = [item for item in fits if item.site_id == site_id]
        return [item.model_dump() for item in fits]

    context.list_fits = list_fits

    @app.post("/projects/{key}/fits", dependencies=[Depends(auth)])
    async def create_fit(key: str, body: dict) -> dict:
        from mechscape.models.project import FitRequest, FitRun

        context.writable(key)
        path = _unkey(key)
        store = context.srv.get_store(path)
        try:
            request = FitRequest.model_validate(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        run = FitRun(
            site_id=request.site_id,
            curve_index=request.curve_index,
            status="queued",
            config=request.model_dump(),
        )
        document = context.document_for(store)
        document.fits.append(run)
        context.save_document(store, document)
        job = context.srv.new_job(key, "refit")

        async def _work() -> None:
            from mechscape.io.curves import refit_site

            job.status = "running"
            job.emit(message=f"re-fitting niche {request.site_id}")
            try:
                asyncio.get_running_loop()
                fitted = await asyncio.to_thread(lambda: refit_site(store, request))
                fitted.id = run.id
                fitted.created_at = run.created_at
                fitted.status = "cancelled" if job.cancel_requested else "done"
                latest = context.document_for(store)
                latest.fits = [fitted if item.id == run.id else item for item in latest.fits]
                context.save_document(store, latest)
                job.metrics = {
                    "fit_id": run.id,
                    "site_id": request.site_id,
                    "fit": fitted.model_dump(),
                }
                job.status = fitted.status
            except Exception as exc:
                import traceback

                latest = context.document_for(store)
                for item in latest.fits:
                    if item.id == run.id:
                        item.status = "failed"
                        item.error = f"{type(exc).__name__}: {exc}"
                context.save_document(store, latest)
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"refit {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id, "fit_id": run.id}

    context.create_fit = create_fit

    @app.post("/projects/{key}/fits/{fit_id}/activate", dependencies=[Depends(auth)])
    def activate_fit(key: str, fit_id: str) -> dict:
        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        document = context.document_for(store)
        selected = next((item for item in document.fits if item.id == fit_id), None)
        if selected is None:
            raise HTTPException(404, "no such fit run")
        if selected.status != "done":
            raise HTTPException(409, "only a completed fit can be activated")
        for item in document.fits:
            if item.site_id == selected.site_id:
                item.active = item.id == fit_id
        context.save_document(store, document)
        return selected.model_dump()

    context.activate_fit = activate_fit
