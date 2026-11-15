from __future__ import annotations
from mechscape.api.context import _unkey, parameter_table
import asyncio
import json
from fastapi import Depends, HTTPException
from fastapi.responses import Response


def register_routes(app, context):
    auth = context.auth

    @app.get("/explore/interpolation/providers", dependencies=[Depends(auth)])
    def interpolation_providers() -> dict:
        from mechscape.application.interpolation import provider_catalog

        return {"providers": provider_catalog()}

    context.interpolation_providers = interpolation_providers

    @app.get("/projects/{key}/interpolations", dependencies=[Depends(auth)])
    def interpolations(key: str, cs: str = "stage_um") -> dict:
        from mechscape.application.interpolation import interpolation_catalog_json

        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        return interpolation_catalog_json(context.srv.get_store(_unkey(key)), cs)

    context.interpolations = interpolations

    @app.post("/projects/{key}/interpolations", dependencies=[Depends(auth)])
    async def create_interpolation(key: str, body: dict) -> dict:
        from mechscape.application.interpolation import (
            INTERPOLATION_PROVIDER_ID,
            get_provider,
            run_interpolation,
        )

        context.writable(key)
        path = _unkey(key)
        store = context.srv.get_store(path)
        provider_id = str(body.get("provider_id") or INTERPOLATION_PROVIDER_ID)
        try:
            provider = get_provider(provider_id)
            (available, reason) = provider.available()
            if not available:
                raise ValueError(reason or f"Provider {provider_id!r} is unavailable")
            collection_id = str(body.get("collection_id", "")).strip()
            quantity = str(body.get("quantity", "")).strip()
            if not collection_id:
                raise ValueError("Choose one scan collection to interpolate")
            if not any(
                (
                    str(item.get("id")) == collection_id
                    for item in store.manifest.get("scan_catalog", {}).get("collections", [])
                )
            ):
                raise LookupError(f"No scan collection named {collection_id!r}")
            if "mech" not in store.sdata.tables or quantity not in parameter_table(store).var_names:
                raise ValueError(f"Channel {quantity!r} is unavailable")
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        job = context.srv.new_job(key, "spatial_interpolation")
        job.metrics = {
            "provider_id": provider_id,
            "phase": "queued",
            "progress": 0.0,
            "message": "Spatial interpolation queued",
        }

        async def _work() -> None:
            import time as _time
            import traceback

            job.status = "running"

            def progress(phase: str, fraction: float, message: str) -> None:
                job.metrics.update(
                    phase=phase, progress=max(0.0, min(1.0, float(fraction))), message=message
                )
                job.emit(message=message, metrics=job.metrics)

            try:
                asyncio.get_running_loop()
                layer = await asyncio.to_thread(
                    lambda: run_interpolation(
                        store, body, progress=progress, cancelled=lambda: job.cancel_requested
                    ),
                )
                if job.cancel_requested:
                    job.status = "cancelled"
                else:
                    job.metrics.update(
                        phase="complete",
                        progress=1.0,
                        message="Interpolation layer ready",
                        layer=layer,
                        layer_id=layer["id"],
                    )
                    job.status = "done"
                    context.srv.reload(path)
            except InterruptedError:
                job.status = "cancelled"
                job.metrics.update(message="Spatial interpolation cancelled")
            except Exception as exc:
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                job.finished = _time.time()
                job.emit(
                    message=f"spatial interpolation {job.status}",
                    metrics=job.metrics,
                    error=job.error,
                )

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.create_interpolation = create_interpolation

    @app.get("/projects/{key}/interpolations/{layer_id}/image", dependencies=[Depends(auth)])
    def interpolation_image(
        key: str,
        layer_id: str,
        low: float = 2.0,
        high: float = 98.0,
        palette: str = "viridis",
        cs: str = "stage_um",
    ) -> Response:
        from mechscape.application.interpolation import interpolation_image_png

        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "contrast percentiles must satisfy 0 <= low < high <= 100")
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported interpolation palette")
        try:
            (png, meta) = interpolation_image_png(
                context.srv.get_store(_unkey(key)),
                layer_id,
                low=low,
                high=high,
                palette=palette,
                coord_system=cs,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(
            png,
            media_type="image/png",
            headers={
                "X-Interpolation-Meta": json.dumps(meta),
                "Access-Control-Expose-Headers": "X-Interpolation-Meta",
            },
        )

    context.interpolation_image = interpolation_image

    @app.delete("/projects/{key}/interpolations/{layer_id}", dependencies=[Depends(auth)])
    def delete_interpolation(key: str, layer_id: str) -> dict:
        from mechscape.application.interpolation import remove_interpolation

        context.writable(key)
        try:
            remove_interpolation(context.srv.get_store(_unkey(key)), layer_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        context.srv.reload(_unkey(key))
        return {"removed": layer_id}

    context.delete_interpolation = delete_interpolation
