"""Authenticated parameter publication, querying, and eligibility previews."""

from __future__ import annotations

import asyncio
import csv
import io
import time

from fastapi import Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from mechscape.preprocess import features
from mechscape.models.project import AnalysisRequest, FeatureQuery


class PublishRequest(BaseModel):
    run_id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str = ""
    feature_ids: list[str] | None = None
    expected_revision: str
    preview_hash: str
    activate: bool = True


class ActivateRequest(BaseModel):
    expected_revision: str


def register_feature_routes(app, srv, auth, writable, unkey, document_for):
    def store_for(key):
        try:
            return srv.get_store(unkey(key))
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    def read(operation, *args):
        try:
            return operation(*args)
        except (ValueError, KeyError, FileNotFoundError, StopIteration) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/feature-sets", dependencies=[Depends(auth)])
    def sets(key: str):
        return read(features.list_sets, store_for(key))

    @app.post(
        "/projects/{key}/preprocessing/runs/{run_id}/features/preview", dependencies=[Depends(auth)]
    )
    async def preview(key: str, run_id: str):
        try:
            return await asyncio.to_thread(features.preview_features, store_for(key), run_id)
        except (ValueError, KeyError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/projects/{key}/feature-sets", dependencies=[Depends(auth)])
    async def publish(key: str, body: PublishRequest):
        writable(key)
        if any(
            job.project == key and job.status in {"queued", "running"} for job in srv.jobs.values()
        ):
            raise HTTPException(409, "Wait for the current project job")
        store = store_for(key)
        if body.expected_revision != features.project_revision(store):
            raise HTTPException(409, "Project changed; review parameters again")
        job = srv.new_job(key, "publish_parameters")
        loop = asyncio.get_running_loop()

        def progress(**event):
            def emit():
                job.metrics.update(event)
                job.emit(metrics=job.metrics)

            loop.call_soon_threadsafe(emit)

        async def work():
            job.status = "running"
            try:
                record = await asyncio.to_thread(
                    features.publish_set,
                    store,
                    body.run_id,
                    name=body.name,
                    feature_ids=body.feature_ids,
                    expected_revision=body.expected_revision,
                    preview_hash=body.preview_hash,
                    activate=body.activate,
                    cancelled=lambda: job.cancel_requested,
                    progress=progress,
                )
                job.metrics.update(feature_set_id=record["id"], name=record["name"])
                job.status = "done"
            except InterruptedError:
                job.status = "cancelled"
            except Exception as exc:
                job.status, job.error = "failed", str(exc)
            finally:
                job.finished = time.time()
                job.emit(metrics=job.metrics, error=job.error)

        asyncio.create_task(work())
        return {"job_id": job.id}

    @app.post("/projects/{key}/feature-sets/{set_id}/activate", dependencies=[Depends(auth)])
    def activate(key: str, set_id: str, body: ActivateRequest):
        writable(key)
        if any(
            job.project == key and job.status in {"queued", "running"} for job in srv.jobs.values()
        ):
            raise HTTPException(409, "Wait for the current project job")
        return read(
            features.activate_set,
            store_for(key),
            None if set_id == "original" else set_id,
            body.expected_revision,
        )

    @app.post("/projects/{key}/features/summary", dependencies=[Depends(auth)])
    def summary(key: str, query: FeatureQuery):
        return read(features.feature_summary, store_for(key), query)

    @app.get("/projects/{key}/features/{feature_id}/sites/{site_id}", dependencies=[Depends(auth)])
    def detail(key: str, feature_id: str, site_id: str, feature_set_id: str | None = None):
        return read(features.feature_detail, store_for(key), site_id, feature_id, feature_set_id)

    @app.post("/projects/{key}/features/query", dependencies=[Depends(auth)])
    def query(key: str, body: FeatureQuery, format: str = "json"):
        import numpy as np

        table, names, ids, mask, values, quality = read(
            features.query_features, store_for(key), body
        )
        matched = np.flatnonzero(mask)
        coords = np.asarray(table.obsm["spatial"])
        source = table.uns.get("mechanical_feature_set", {})

        def row_for(i):
            row = {
                "niche_id": str(ids[i]),
                "x_um": float(coords[i, 0]),
                "y_um": float(coords[i, 1]),
            }
            if source:
                row.update(
                    parameter_set_id=source["id"],
                    parameter_set_hash=source["content_hash"],
                    source_run=source["run_id"],
                )
            for col, name in enumerate(names):
                row[name] = float(values[i, col]) if np.isfinite(values[i, col]) else None
                row[f"{name}.quality"] = features.QUALITY[int(quality[i, col])]
                row[f"{name}.unit"] = str(table.var.loc[name].get("unit", ""))
            return row

        if format == "csv":
            fields = ["niche_id", "x_um", "y_um"]
            if source:
                fields += ["parameter_set_id", "parameter_set_hash", "source_run"]
            for name in names:
                fields += [name, f"{name}.quality", f"{name}.unit"]

            def chunks():
                buffer = io.StringIO(newline="")
                writer = csv.DictWriter(buffer, fieldnames=fields)
                writer.writeheader()
                for count, i in enumerate(matched, 1):
                    writer.writerow(row_for(i))
                    if count % 1000 == 0:
                        yield buffer.getvalue()
                        buffer.seek(0)
                        buffer.truncate(0)
                yield buffer.getvalue()

            return StreamingResponse(chunks(), media_type="text/csv")
        rows = [row_for(i) for i in matched[body.offset : body.offset + body.limit]]
        if format in {"arrow", "parquet"}:
            import pyarrow as pa
            import pyarrow.parquet as pq

            frame = pa.Table.from_pylist(rows)
            sink = pa.BufferOutputStream()
            if format == "arrow":
                with pa.ipc.new_stream(sink, frame.schema) as writer:
                    writer.write_table(frame)
                return Response(
                    sink.getvalue().to_pybytes(), media_type="application/vnd.apache.arrow.stream"
                )
            if format == "parquet":
                pq.write_table(frame, sink)
                return Response(
                    sink.getvalue().to_pybytes(), media_type="application/vnd.apache.parquet"
                )
        if format != "json":
            raise HTTPException(400, "Unknown table format")
        return {"rows": rows, "total": len(matched), "offset": body.offset, "limit": body.limit}

    @app.post("/projects/{key}/analyses/preview", dependencies=[Depends(auth)])
    def analysis_preview(key: str, body: AnalysisRequest):
        from mechscape.application.analysis_inputs import prepare_inputs

        if body.kind not in {
            "group_compare",
            "correlation",
            "pca",
            "cluster",
            "moran",
            "variogram",
        }:
            raise HTTPException(409, "this analysis requires an OS-sandboxed plugin worker")
        store = store_for(key)
        _, _, _, snapshot = read(prepare_inputs, store, body, document_for(store).groups)
        return snapshot
