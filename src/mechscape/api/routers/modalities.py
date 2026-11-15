from __future__ import annotations
from mechscape.api.context import _unkey, project_lock
import asyncio
from pathlib import Path
from typing import Any
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/modalities", dependencies=[Depends(auth)])
    def modality_catalog(key: str) -> dict:
        store = context.srv.get_store(_unkey(key))
        return {
            "layers": [item.model_dump() for item in context.document_for(store).modality_layers]
        }

    context.modality_catalog = modality_catalog

    @app.post(
        "/projects/{key}/modalities/spatial-transcriptomics/inspect", dependencies=[Depends(auth)]
    )
    def inspect_spatial_transcriptomics(key: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import inspect_source

        context.srv.get_store(_unkey(key))
        try:
            return inspect_source(str(body.get("path", "")))
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    context.inspect_spatial_transcriptomics = inspect_spatial_transcriptomics

    @app.post("/projects/{key}/modalities/spatial-transcriptomics", dependencies=[Depends(auth)])
    async def import_spatial_transcriptomics(key: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import import_source

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        source = str(body.get("path", "")).strip()
        if not source:
            raise HTTPException(422, "choose a spatial transcriptomics folder")
        job = context.srv.new_job(key, "spatial_transcriptomics_import")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="importing sparse counts and spot coordinates")
            try:
                asyncio.get_running_loop()
                layer = await asyncio.to_thread(
                    lambda: import_source(store, source, cancelled=lambda: job.cancel_requested),
                )
                job.status = "done"
                job.metrics = {"layer": layer.model_dump(), "layer_id": layer.id}
            except Exception as exc:
                job.status = "cancelled" if job.cancel_requested else "failed"
                job.error = str(exc)
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(
                    message=f"spatial transcriptomics import {job.status}",
                    metrics=job.metrics,
                    error=job.error,
                )

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.import_spatial_transcriptomics = import_spatial_transcriptomics

    @app.post("/projects/{key}/modalities/scils/inspect", dependencies=[Depends(auth)])
    def inspect_scils(key: str, body: dict) -> dict:
        from mechscape.io.scils import inspect_source

        context.srv.get_store(_unkey(key))
        try:
            return inspect_source(str(body.get("path", "")))
        except (OSError, ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc

    context.inspect_scils = inspect_scils

    @app.post("/projects/{key}/modalities/scils", dependencies=[Depends(auth)])
    async def import_scils(key: str, body: dict) -> dict:
        from mechscape.io.scils import inspect_source
        from mechscape.application.imports.multimodal import import_modality
        import hashlib

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        try:
            inspection = await asyncio.to_thread(inspect_source, str(body.get("path", "")))
        except (OSError, ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if any(
            (
                job.project == key and job.status in {"queued", "running"}
                for job in context.srv.jobs.values()
            )
        ):
            raise HTTPException(
                409, "Wait for this project's active job before importing SCiLS data"
            )
        source = {
            "path": inspection["source"],
            "name": inspection["name"],
            "modality": "spatial_metabolomics",
            "relationship": "unknown",
            "id": hashlib.sha256(
                f"spatial_metabolomics:{inspection['source']}".encode()
            ).hexdigest()[:16],
        }
        job = context.srv.new_job(key, "spatial_metabolomics_import")

        async def work():
            import time

            job.status = "running"
            job.emit(message="Importing SCiLS spectra and validating spot IDs")
            try:

                def run():
                    with project_lock(store):
                        return import_modality(
                            store, source, cancelled=lambda: job.cancel_requested
                        )

                result = await asyncio.to_thread(run)
                job.status = "done"
                job.metrics = result
            except Exception as exc:
                job.status = "cancelled" if job.cancel_requested else "failed"
                job.error = str(exc)
            finally:
                job.finished = time.time()
                job.emit(message=f"SCiLS import {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(work())
        return {"job_id": job.id}

    context.import_scils = import_scils

    @app.get("/projects/{key}/modalities/{layer_id}/ion", dependencies=[Depends(auth)])
    def modality_ion(
        key: str, layer_id: str, q: str, tolerance_ppm: float = 10, limit: int = 20000
    ) -> dict:
        from mechscape.io.scils import ion_values

        if not 1 <= limit <= 20000:
            raise HTTPException(422, "limit must be 1..20000")
        store = context.srv.get_store(_unkey(key))
        layer = next(
            (item for item in context.document_for(store).modality_layers if item.id == layer_id),
            None,
        )
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            return ion_values(store, layer, q, tolerance_ppm=tolerance_ppm, limit=limit)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc

    context.modality_ion = modality_ion

    @app.get("/projects/{key}/modalities/{layer_id}/gene", dependencies=[Depends(auth)])
    def modality_gene(key: str, layer_id: str, q: str, limit: int = 5000) -> dict:
        from mechscape.io.spatial_transcriptomics import gene_values

        if not 1 <= limit <= 20000:
            raise HTTPException(422, "limit must be 1..20000")
        store = context.srv.get_store(_unkey(key))
        layer = next(
            (item for item in context.document_for(store).modality_layers if item.id == layer_id),
            None,
        )
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            return gene_values(store, layer, q, limit=limit)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    context.modality_gene = modality_gene

    @app.get("/projects/{key}/modalities/{layer_id}/spots", dependencies=[Depends(auth)])
    def modality_spots(
        key: str, layer_id: str, offset: int = 0, limit: int = 20000, frame: str = "source"
    ) -> dict:
        from mechscape.io.spatial_transcriptomics import spot_observations

        if offset < 0 or not 1 <= limit <= 20000:
            raise HTTPException(422, "offset must be non-negative and limit must be 1..20000")
        store = context.srv.get_store(_unkey(key))
        layer = next(
            (item for item in context.document_for(store).modality_layers if item.id == layer_id),
            None,
        )
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            return spot_observations(store, layer, offset=offset, limit=limit, frame=frame)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    context.modality_spots = modality_spots

    @app.post(
        "/projects/{key}/modalities/{layer_id}/registration/preview", dependencies=[Depends(auth)]
    )
    def preview_spatial_registration(key: str, layer_id: str, body: dict) -> dict:
        from uuid import uuid4
        from mechscape.io.spatial_transcriptomics import registration_preview

        store = context.srv.get_store(_unkey(key))
        layer = next(
            (item for item in context.document_for(store).modality_layers if item.id == layer_id),
            None,
        )
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            candidate = registration_preview(
                layer,
                body.get("source_points_px", []),
                body.get("target_points_um", []),
                method=body.get("method", "affine"),
                affine=body.get("affine"),
                smoothing=float(body.get("smoothing", 0)),
            )
            from mechscape.io.spatial_transcriptomics import (
                spot_observations,
                map_registration_points,
            )
            import numpy as np

            source_spots = spot_observations(store, layer, limit=20000)["spots"]
            mapped = map_registration_points(
                candidate,
                np.array([[spot["x"], spot["y"]] for spot in source_spots]).reshape(-1, 2),
            )
            candidate["preview_spots"] = [
                {"barcode": spot["barcode"], "x": float(point[0]), "y": float(point[1])}
                for (spot, point) in zip(source_spots, mapped)
            ]
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        candidate_id = uuid4().hex
        response = {
            **candidate,
            "candidate_id": candidate_id,
            "project_key": key,
            "layer_id": layer_id,
        }
        context.srv.registration_candidates[candidate_id] = {
            name: value for (name, value) in response.items() if name != "preview_spots"
        }
        while len(context.srv.registration_candidates) > 32:
            context.srv.registration_candidates.pop(
                next(iter(context.srv.registration_candidates)), None
            )
        return response

    context.preview_spatial_registration = preview_spatial_registration

    @app.post(
        "/projects/{key}/modalities/{layer_id}/registration/commit", dependencies=[Depends(auth)]
    )
    def commit_spatial_registration(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import commit_registration

        context.writable(key)
        candidate_id = str(body.get("candidate_id", ""))
        candidate = context.srv.registration_candidates.get(candidate_id)
        if (
            candidate is None
            or candidate.get("project_key") != key
            or candidate.get("layer_id") != layer_id
        ):
            raise HTTPException(404, "registration preview expired or belongs to another layer")
        try:
            layer = commit_registration(context.srv.get_store(_unkey(key)), layer_id, candidate)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        context.srv.registration_candidates.pop(candidate_id, None)
        return layer.model_dump()

    context.commit_spatial_registration = commit_spatial_registration

    @app.post(
        "/projects/{key}/modalities/{layer_id}/registration/activate", dependencies=[Depends(auth)]
    )
    def activate_spatial_registration(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import activate_registration

        context.writable(key)
        transform_id = body.get("transform_id")
        if transform_id is not None and (not isinstance(transform_id, str)):
            raise HTTPException(422, "transform_id must be a string or null")
        try:
            layer = activate_registration(
                context.srv.get_store(_unkey(key)), layer_id, transform_id
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return layer.model_dump()

    context.activate_spatial_registration = activate_spatial_registration

    @app.get("/projects/{key}/modalities/{layer_id}/reference-image", dependencies=[Depends(auth)])
    def modality_reference_image(key: str, layer_id: str):
        from fastapi.responses import FileResponse

        store = context.srv.get_store(_unkey(key))
        layer = next(
            (item for item in context.document_for(store).modality_layers if item.id == layer_id),
            None,
        )
        if layer is None or layer.modality != "spatial_transcriptomics":
            raise HTTPException(404, "spatial transcriptomics layer not found")
        path = Path(str(layer.metadata.get("reference_image") or ""))
        if (
            path.suffix.lower() != ".png"
            or not path.is_file()
            or path.stat().st_size > 50 * 1024 * 1024
        ):
            raise HTTPException(404, "reference image is unavailable")
        return FileResponse(path, media_type="image/png")

    context.modality_reference_image = modality_reference_image

    @app.post("/projects/{key}/imports/modalities", dependencies=[Depends(auth)])
    async def import_sample_modalities(key: str, body: dict[str, Any]) -> dict:
        from mechscape.models.project import ImportInspectRequest
        from mechscape.application.imports.multimodal import (
            discover,
            selected_sources,
            import_modality,
        )

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        try:
            request = ImportInspectRequest.model_validate(body)
            discovery = await asyncio.to_thread(
                discover,
                request.sample_folder or request.source_folder,
                sample_manifest=request.sample_manifest,
                acquisition_id=request.acquisition_id,
            )
            selected = selected_sources(discovery, request.selected_modality_ids)
            recorded = store.manifest.get("_import_source")
            if recorded and Path(recorded).resolve() not in {
                Path(item["path"]).resolve() for item in discovery["mechanomics_sources"]
            }:
                raise ValueError(
                    "The selected sample does not belong to this project's mechanomics acquisition"
                )
            if not selected:
                raise ValueError("Select at least one omics source to import")
            if any(
                (
                    job.project == key and job.status in {"queued", "running"}
                    for job in context.srv.jobs.values()
                )
            ):
                raise ValueError(
                    "Wait for this project's active job before importing additional omics"
                )
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        job = context.srv.new_job(key, "import")
        job.metrics = {
            "destination": str(store.path),
            "steps": [
                {
                    "id": item["id"],
                    "label": f"Import {item['label']}: {item['name']}",
                    "status": "queued",
                }
                for item in selected
            ],
        }

        async def work():
            import time

            job.status = "running"
            try:
                for item, step in zip(selected, job.metrics["steps"]):
                    if job.cancel_requested:
                        job.status = "cancelled"
                        return
                    step["status"] = "running"
                    job.emit(metrics=job.metrics)

                    def run(item=item):
                        with project_lock(store):
                            return import_modality(
                                store, item, cancelled=lambda: job.cancel_requested
                            )

                    result = await asyncio.to_thread(run)
                    step.update(status="skipped" if result.get("skipped") else "done", **result)
                    job.emit(metrics=job.metrics)
                job.metrics.update(project=context._project_summary(store), project_key=key)
                job.status = "done"
            except Exception as exc:
                step["status"] = "cancelled" if job.cancel_requested else "failed"
                job.status = step["status"]
                job.error = str(exc)
            finally:
                job.finished = time.time()
                job.emit(metrics=job.metrics, error=job.error)

        asyncio.create_task(work())
        return {"job_id": job.id, "destination": str(store.path), "project_key": key}

    context.import_sample_modalities = import_sample_modalities
