"""Authenticated recipe, preview and project batch routes."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

from mechscape.models.recipes import (
    PreprocessRecipe,
    import_jpk_recipe,
    native_recipe,
    recipe_issues,
)


class PreviewRequest(BaseModel):
    source_folder: Path
    recipe: PreprocessRecipe
    selected_collection_ids: list[str] = Field(default_factory=list)
    acquisition_id: str = ""
    curve_index: int | None = Field(None, ge=0)


class BatchRequest(PreviewRequest):
    raw_retention: Literal["managed", "linked"] = "managed"
    preview_recipe_hash: str
    retry_run: str | None = Field(None, pattern=r"^[a-f0-9]{16}$")


def register_preprocessing_routes(app, srv, auth, writable, unkey):
    from mechscape.application.processing.curve_workflow import (
        activate_run,
        list_runs,
        preview_recipe,
        run_batch,
    )

    def project_store(key: str):
        try:
            return srv.get_store(unkey(key))
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/preprocessing/recipes/default", dependencies=[Depends(auth)])
    def default_recipe(engine_version: Literal["1.1.0", "1.2.0", "1.3.0"] = "1.1.0"):
        return native_recipe(engine_version).model_dump()

    @app.post("/preprocessing/recipes/inspect", dependencies=[Depends(auth)])
    def inspect_recipe(body: dict):
        try:
            path = Path(str(body.get("path", "")))
            if path.suffix == ".json":
                if path.stat().st_size > 1024 * 1024:
                    raise ValueError("Recipe exceeds 1 MB")
                recipe = PreprocessRecipe.model_validate_json(path.read_text())
            else:
                recipe = import_jpk_recipe(path)
            return {"recipe": recipe.model_dump(), "blockers": recipe_issues(recipe)}
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/preprocessing/recipes/validate", dependencies=[Depends(auth)])
    def validate_recipe(recipe: PreprocessRecipe):
        return {"recipe_hash": recipe.fingerprint(), "blockers": recipe_issues(recipe)}

    @app.post("/preprocessing/preview", dependencies=[Depends(auth)])
    async def preview(body: PreviewRequest):
        try:
            return await asyncio.to_thread(
                preview_recipe,
                body.source_folder,
                body.recipe,
                body.selected_collection_ids,
                body.acquisition_id,
                body.curve_index,
            )
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/preprocessing/runs", dependencies=[Depends(auth)])
    def runs(key: str):
        store = project_store(key)
        return {"runs": list_runs(store), "active_run": store.manifest.get("active_preprocess_run")}

    @app.post("/projects/{key}/preprocessing/preview", dependencies=[Depends(auth)])
    async def project_preview(key: str, body: PreviewRequest):
        try:
            return await asyncio.to_thread(
                preview_recipe,
                body.source_folder,
                body.recipe,
                body.selected_collection_ids,
                body.acquisition_id,
                body.curve_index,
                project_store(key),
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/projects/{key}/preprocessing/runs", dependencies=[Depends(auth)])
    async def batch(key: str, body: BatchRequest):
        writable(key)
        if recipe_issues(body.recipe):
            raise HTTPException(422, "; ".join(recipe_issues(body.recipe)))
        if body.preview_recipe_hash != body.recipe.fingerprint():
            raise HTTPException(409, "Preview the current recipe before starting a batch")
        if any(j.project == key and j.status in {"running", "queued"} for j in srv.jobs.values()):
            raise HTTPException(409, "Wait for the current project job to finish")
        store = project_store(key)
        job = srv.new_job(key, "preprocess")
        loop = asyncio.get_running_loop()

        def report(**metrics):
            def emit():
                job.metrics.update(metrics)
                job.emit(metrics=job.metrics)

            loop.call_soon_threadsafe(emit)

        async def work():
            job.status = "running"
            try:
                record = await asyncio.to_thread(
                    run_batch,
                    store,
                    body.source_folder,
                    body.recipe,
                    body.selected_collection_ids,
                    retention=body.raw_retention,
                    cancelled=lambda: job.cancel_requested,
                    progress=report,
                    retry_run=body.retry_run,
                )
                job.metrics.update(run=record, run_id=record["id"])
                job.status = record["status"]
            except Exception as exc:
                job.status, job.error = "failed", str(exc)
            finally:
                job.finished = time.time()
                job.emit(metrics=job.metrics, error=job.error)

        asyncio.create_task(work())
        return {"job_id": job.id}

    @app.post("/projects/{key}/preprocessing/runs/{run_id}/activate", dependencies=[Depends(auth)])
    def activate(key: str, run_id: str):
        writable(key)
        if any(j.project == key and j.status in {"running", "queued"} for j in srv.jobs.values()):
            raise HTTPException(409, "Wait for the current project job to finish")
        try:
            return activate_run(project_store(key), run_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
