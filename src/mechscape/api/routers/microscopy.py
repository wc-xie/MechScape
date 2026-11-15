from __future__ import annotations
from mechscape.api.context import _unkey
import asyncio
from fastapi import Depends, HTTPException
from fastapi.responses import Response


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/microscopy", dependencies=[Depends(auth)])
    def microscopy_catalog(key: str) -> dict:
        from mechscape.io.microscopy import catalog_json

        return catalog_json(context.srv.get_store(_unkey(key)))

    context.microscopy_catalog = microscopy_catalog

    @app.post("/projects/{key}/microscopy/inspect", dependencies=[Depends(auth)])
    async def inspect_microscopy(key: str, body: dict) -> dict:
        from mechscape.io.microscopy import inspect_source

        context.srv.get_store(_unkey(key))
        source = str(body.get("path", "")).strip()
        if not source:
            raise HTTPException(400, "microscopy path is required")
        job = context.srv.new_job(key, "microscopy_inspect")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="inspecting microscopy metadata")
            try:
                asyncio.get_running_loop()
                inspection = await asyncio.to_thread(lambda: inspect_source(source))
                job.metrics = {"inspection": inspection}
                job.status = "done"
            except Exception as exc:
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(
                    message=f"microscopy inspection {job.status}",
                    metrics=job.metrics,
                    error=job.error,
                )

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.inspect_microscopy = inspect_microscopy

    @app.post("/projects/{key}/microscopy", dependencies=[Depends(auth)])
    async def add_microscopy(key: str, body: dict) -> dict:
        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        job = context.srv.new_job(key, "microscopy_import")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="linking microscopy image")
            try:
                asyncio.get_running_loop()
                from mechscape.application.services import add_microscopy as add

                layer = await asyncio.to_thread(lambda: add(store, body))
                job.metrics = {"layer": layer, "layer_id": layer["id"]}
                job.status = "done"
            except Exception as exc:
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(
                    message=f"microscopy import {job.status}", metrics=job.metrics, error=job.error
                )

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.add_microscopy = add_microscopy

    @app.get(
        "/projects/{key}/microscopy/{layer_id}/tiles/{z}/{x}/{y}.png", dependencies=[Depends(auth)]
    )
    def microscopy_tile(
        key: str,
        layer_id: str,
        z: int,
        x: int,
        y: int,
        channel: str = "composite",
        low: float = 1.0,
        high: float = 99.0,
        palette: str = "viridis",
        gamma: float = 1.0,
    ) -> Response:
        from mechscape.io.microscopy import render_tile

        if not 0 <= low < high <= 100:
            raise HTTPException(400, "contrast percentiles must satisfy 0 <= low < high <= 100")
        if gamma <= 0:
            raise HTTPException(400, "gamma must be positive")
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported microscopy palette")
        try:
            png = render_tile(
                context.srv.get_store(_unkey(key)),
                layer_id,
                z,
                x,
                y,
                channel,
                low,
                high,
                palette,
                gamma,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, IndexError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except (FileNotFoundError, RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return Response(
            png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
        )

    context.microscopy_tile = microscopy_tile

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/auto-registration", dependencies=[Depends(auth)]
    )
    async def auto_register_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.science.registration.auto_registration import (
            PROVIDER_ID,
            ProviderUnavailable,
            RegistrationCancelled,
            get_provider,
        )
        from mechscape.io.microscopy import auto_registration_preflight

        context.writable(key)
        path = _unkey(key)
        store = context.srv.get_store(path)
        provider_id = str(body.get("provider_id", PROVIDER_ID))
        if str(body.get("target_kind", "tissue")) != "tissue":
            raise HTTPException(
                400, "Automatic registration currently supports the BF tissue target"
            )
        try:
            provider = get_provider(provider_id)
            (available, reason) = provider.available()
            if not available:
                raise ProviderUnavailable(reason)
            layer = auto_registration_preflight(store, layer_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ProviderUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(409, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        job = context.srv.new_job(key, "microscopy_auto_registration")

        def report(phase: str, fraction: float, message: str) -> None:
            job.metrics = {
                "phase": phase,
                "progress": max(0.0, min(1.0, float(fraction))),
                "message": message,
            }
            job.emit(message=message, metrics=job.metrics)

        async def _work() -> None:
            job.status = "running"
            report("prepare", 0.0, "Preparing automatic BF–microscopy registration")
            try:
                asyncio.get_running_loop()
                candidate = await asyncio.to_thread(
                    lambda: provider.run(
                        store, layer, progress=report, cancelled=lambda: job.cancel_requested
                    ),
                )
                if job.cancel_requested:
                    job.status = "cancelled"
                else:
                    candidate["project_key"] = key
                    candidate["layer_id"] = layer_id
                    context.srv.registration_candidates[candidate["candidate_id"]] = candidate
                    while len(context.srv.registration_candidates) > 32:
                        oldest = min(
                            context.srv.registration_candidates.values(),
                            key=lambda item: float(item.get("created_at", 0)),
                        )
                        context.srv.registration_candidates.pop(str(oldest["candidate_id"]), None)
                    job.metrics = {"candidate": candidate, "progress": 1.0, "phase": "done"}
                    job.status = "done"
            except RegistrationCancelled:
                job.status = "cancelled"
                job.error = None
            except Exception as exc:
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(
                    message=f"automatic microscopy registration {job.status}",
                    metrics=job.metrics,
                    error=job.error,
                )

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.auto_register_microscopy = auto_register_microscopy

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/auto-registration/apply",
        dependencies=[Depends(auth)],
    )
    def apply_auto_register_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import apply_auto_registration

        context.writable(key)
        candidate_id = str(body.get("candidate_id", "")).strip()
        if not candidate_id:
            raise HTTPException(400, "automatic registration candidate_id is required")
        candidate = context.srv.registration_candidates.get(candidate_id)
        if candidate is None:
            raise HTTPException(404, "automatic registration preview expired; run it again")
        if candidate.get("project_key") != key or candidate.get("layer_id") != layer_id:
            raise HTTPException(409, "automatic registration preview belongs to another layer")
        variant = str(body.get("variant", candidate.get("recommended_variant", "affine")))
        try:
            layer = apply_auto_registration(
                context.srv.get_store(_unkey(key)), layer_id, candidate, variant
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc
        context.srv.registration_candidates.pop(candidate_id, None)
        store = context.srv.get_store(_unkey(key))
        document = context.document_for(store)
        for item in document.modality_layers:
            if item.id == layer_id:
                item.transform_ids.append(f"{layer_id}:{layer.get('registration_revision', 0)}")
        context.save_document(store, document)
        return {"layer": layer, "selected_variant": variant}

    context.apply_auto_register_microscopy = apply_auto_register_microscopy

    @app.post("/projects/{key}/microscopy/{layer_id}/registration", dependencies=[Depends(auth)])
    def register_microscopy(key: str, layer_id: str, body: dict) -> dict:

        context.writable(key)
        try:
            store = context.srv.get_store(_unkey(key))
            from mechscape.application.services import register_microscopy as apply

            result = apply(store, layer_id, body)
            return result
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.register_microscopy = register_microscopy

    @app.post("/projects/{key}/microscopy/{layer_id}/relink", dependencies=[Depends(auth)])
    def relink_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import relink_layer

        context.writable(key)
        path = str(body.get("path", "")).strip()
        if not path:
            raise HTTPException(400, "replacement microscopy path is required")
        try:
            return relink_layer(context.srv.get_store(_unkey(key)), layer_id, path)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.relink_microscopy = relink_microscopy

    @app.delete("/projects/{key}/microscopy/{layer_id}", dependencies=[Depends(auth)])
    def delete_microscopy(key: str, layer_id: str) -> dict:
        from mechscape.io.microscopy import remove_layer

        context.writable(key)
        try:
            store = context.srv.get_store(_unkey(key))
            remove_layer(store, layer_id)
            document = context.document_for(store)
            document.modality_layers = [
                item for item in document.modality_layers if item.id != layer_id
            ]
            context.save_document(store, document)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"removed": layer_id}

    context.delete_microscopy = delete_microscopy

    @app.post("/projects/{key}/microscopy/{layer_id}/features", dependencies=[Depends(auth)])
    def microscopy_features_unavailable(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import catalog_json

        catalog = catalog_json(context.srv.get_store(_unkey(key)))
        if not any((layer["id"] == layer_id for layer in catalog["layers"])):
            raise HTTPException(404, f"No microscopy layer named {layer_id!r}")
        raise HTTPException(
            501,
            "Microscopy niche measurement is not available in this recovery build; linked display and registration are available.",
        )

    context.microscopy_features_unavailable = microscopy_features_unavailable
