from __future__ import annotations
from mechscape.api.context import _unkey, parameter_table
import asyncio
import tempfile
from pathlib import Path
from typing import Any
from fastapi import Depends, HTTPException
from fastapi.responses import Response


def register_routes(app, context):
    auth = context.auth

    @app.post("/snapshots/open", dependencies=[Depends(auth)])
    def open_snapshot(body: dict[str, Any]) -> dict:
        from mechscape.io.snapshot import extract_snapshot

        source = Path(str(body.get("path", ""))).expanduser()
        if source.suffix.lower() != ".mscape":
            raise HTTPException(400, "snapshot path must end in .mscape")
        editable = bool(body.get("editable"))
        destination = body.get("destination")
        if editable and (not destination):
            raise HTTPException(400, "destination is required for an editable copy")
        if destination:
            target = Path(str(destination)).expanduser()
            if target.exists():
                if not target.is_dir():
                    raise HTTPException(409, f"destination is not a directory: {target}")
                if any(target.iterdir()):
                    raise HTTPException(409, f"destination is not empty: {target}")
        else:
            target = Path(tempfile.mkdtemp(prefix="mechscape-", suffix=".mscape-project"))
        try:
            store_path = extract_snapshot(source, target)
            store = context.srv.open_store(store_path)
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        resolved = str(store.path.resolve())
        if editable:
            (target / "snapshot.json").rename(target / "source-snapshot.json")
            context.srv.read_only_paths.discard(resolved)
        else:
            context.srv.read_only_paths.add(resolved)
        return context._project_summary(store)

    context.open_snapshot = open_snapshot

    @app.get("/projects/{key}/export/table", dependencies=[Depends(auth)])
    def export_table(
        key: str, format: str = "csv", group_id: str = "", include_excluded: bool = False
    ) -> Response:
        import io
        import numpy as np
        import pandas as pd

        store = context.srv.get_store(_unkey(key))
        adata = parameter_table(store)
        frame = pd.DataFrame(np.asarray(adata.X, dtype=float), columns=list(adata.var_names))
        frame.insert(0, "niche_id", adata.obs["niche_id"].astype(str).to_numpy())
        coords = np.asarray(adata.obsm["spatial"], dtype=float)
        frame.insert(1, "x_um", coords[:, 0])
        frame.insert(2, "y_um", coords[:, 1])
        metadata_columns = [
            "collection_id",
            "collection_label",
            "acquisition_id",
            "method",
            "source_label",
            "timestamp",
            "pixel_row",
            "pixel_column",
            "curve_index",
            "sampling_x_um",
            "sampling_y_um",
            "scan_angle_rad",
            "reflected",
            "positioned",
            "processed",
            "source_file",
            "source_tsv",
        ]
        insert_at = 3
        for column in metadata_columns:
            if column in adata.obs:
                frame.insert(insert_at, column, adata.obs[column].to_numpy())
                insert_at += 1
        import json as _json

        raw_layers = adata.uns.get("frequency_layers", {})
        if isinstance(raw_layers, str):
            try:
                raw_layers = _json.loads(raw_layers)
            except (TypeError, ValueError):
                raw_layers = {}
        if isinstance(raw_layers, dict):
            for frequency, layer in sorted(raw_layers.items(), key=lambda item: float(item[0])):
                if str(layer) not in adata.layers:
                    continue
                values = np.asarray(adata.layers[str(layer)], dtype=float)
                for index, channel in enumerate(map(str, adata.var_names)):
                    if np.isfinite(values[:, index]).any():
                        frame[f"{channel}@{float(frequency):g}Hz"] = values[:, index]
        from mechscape.io.workspace import excluded_niche_ids

        excluded = frame["niche_id"].isin(excluded_niche_ids(store.path))
        if include_excluded:
            frame["qc_excluded"] = excluded
        else:
            frame = frame[~excluded]
        if group_id:
            group = next(
                (item for item in context.document_for(store).groups if item.id == group_id), None
            )
            if group is None:
                raise HTTPException(404, "no such selection group")
            frame = frame[frame["niche_id"].isin(group.niche_ids)]
        if format == "csv":
            return Response(
                frame.to_csv(index=False),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{store.sample_id}.csv"'},
            )
        if format == "parquet":
            buffer = io.BytesIO()
            try:
                frame.to_parquet(buffer, index=False)
            except ImportError as exc:
                raise HTTPException(501, "Parquet export requires pyarrow") from exc
            return Response(
                buffer.getvalue(),
                media_type="application/vnd.apache.parquet",
                headers={
                    "Content-Disposition": f'attachment; filename="{store.sample_id}.parquet"'
                },
            )
        raise HTTPException(400, "format must be csv or parquet")

    context.export_table = export_table

    @app.post("/projects/{key}/snapshots", dependencies=[Depends(auth)])
    async def export_snapshot(key: str, body: dict) -> dict:
        from mechscape.io.snapshot import create_snapshot

        store = context.srv.get_store(_unkey(key))
        output = str(body.get("output", "")).strip()
        if not output:
            raise HTTPException(400, "output path is required")
        compact = bool(body.get("compact", False))
        job = context.srv.new_job(key, "snapshot")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="creating portable snapshot")
            try:
                asyncio.get_running_loop()
                path = await asyncio.to_thread(
                    lambda: create_snapshot(store, output, compact=compact)
                )
                job.status = "cancelled" if job.cancel_requested else "done"
                job.metrics = {"path": str(path), "compact": compact}
            except Exception as exc:
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"snapshot {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.export_snapshot = export_snapshot
