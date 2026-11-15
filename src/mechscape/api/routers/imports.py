from __future__ import annotations
from mechscape.api.context import ImportScansConfig, TiltMergeConfig, _key
import asyncio
from pathlib import Path
from typing import Any
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.post("/imports/discover", dependencies=[Depends(auth)])
    async def discover_sample_import(body: dict[str, Any]) -> dict:
        from mechscape.models.project import ImportInspectRequest
        from mechscape.application.imports.multimodal import discover

        try:
            request = ImportInspectRequest.model_validate(body)
            return await asyncio.to_thread(
                discover,
                request.source_folder,
                sample_manifest=request.sample_manifest,
                acquisition_id=request.acquisition_id,
            )
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.discover_sample_import = discover_sample_import

    @app.post("/imports/inspect", dependencies=[Depends(auth)])
    async def inspect_raw_import(body: dict[str, Any]) -> dict:
        from mechscape.models.project import ImportInspectRequest
        from mechscape.application.imports.inspection import inspect_import

        try:
            request = ImportInspectRequest.model_validate(body)
            asyncio.get_running_loop()
            return await asyncio.to_thread(
                lambda: inspect_import(
                    request.source_folder,
                    sample_id=request.sample_id,
                    sample_manifest=request.sample_manifest,
                    acquisition_id=request.acquisition_id,
                    tiling_folder=request.tiling_folder,
                    base_dir=request.base_dir,
                    qi_folder=request.qi_folder,
                    import_qi=request.import_qi,
                    output_resolution=request.output_resolution,
                    overlap_handling=request.overlap_handling,
                    processing_mode=request.processing_mode,
                    processed_dir=request.processed_dir,
                    selected_collection_ids=request.selected_collection_ids,
                ),
            )
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.inspect_raw_import = inspect_raw_import

    @app.post("/imports", dependencies=[Depends(auth)])
    async def start_raw_import(body: dict[str, Any]) -> dict:
        from mechscape.io.store import is_zarr_store
        from mechscape.models.project import ImportStartRequest
        from mechscape.application.imports.inspection import validate_raw_folder, validate_sample_id

        try:
            request = ImportStartRequest.model_validate(body)
            source = request.source_folder.expanduser().resolve()
            tiling = request.tiling_folder.expanduser().resolve()
            base_dir = request.base_dir.expanduser().resolve()
            from mechscape.application.imports.multimodal import discover, selected_sources

            selected_modalities = []
            if request.selected_modality_ids:
                discovery = await asyncio.to_thread(
                    discover,
                    request.sample_folder or source,
                    sample_manifest=request.sample_manifest,
                    acquisition_id=request.acquisition_id,
                )
                if base_dir not in {
                    Path(item["path"]).resolve() for item in discovery["mechanomics_sources"]
                }:
                    raise ValueError("The AFM acquisition is outside the selected sample")
                selected_modalities = selected_sources(discovery, request.selected_modality_ids)
            sample_id = validate_sample_id(request.sample_id)
            from mechscape.samples import bind_sample
            from mechscape.io.project_root import binding_for_source

            sample_binding = (
                bind_sample(request.sample_manifest, request.acquisition_id, base_dir)
                if request.sample_manifest
                else binding_for_source(base_dir)
            )
            if sample_binding and source != base_dir:
                raise ValueError("Choose the selected AFM acquisition as the raw source folder")
            if request.preprocessing_recipe is not None:
                if request.processing_mode == "jpk_tsv":
                    raise ValueError(
                        "JPK TSV import skips native force-curve processing; remove the preprocessing recipe"
                    )
                from mechscape.models.recipes import recipe_issues

                blockers = recipe_issues(request.preprocessing_recipe)
                if blockers:
                    raise ValueError("; ".join(blockers))
                if request.preview_recipe_hash != request.preprocessing_recipe.fingerprint():
                    raise ValueError("Preview the current recipe before starting import")
            if not source.is_dir():
                raise ValueError(f"Raw data folder does not exist: {source}")
            if not tiling.is_dir():
                raise ValueError(f"Optical tiling folder does not exist: {tiling}")
            if not base_dir.is_dir():
                raise ValueError(f"AFM base folder does not exist: {base_dir}")
            validate_raw_folder(base_dir)
            if request.processing_mode == "jpk_tsv":
                from mechscape.io.scans import discover_scan_collections, processed_tsv_issues

                if request.processed_dir is None:
                    raise ValueError("Choose a JPK processed TSV folder")
                request.processed_dir = request.processed_dir.expanduser().resolve()
                discovery = discover_scan_collections(base_dir, processed_dir=request.processed_dir)
                if not discovery.acquisitions:
                    raise ValueError(
                        "No raw JPK acquisitions are available to match processed TSVs"
                    )
                unknown = set(request.selected_collection_ids) - {
                    collection.id for collection in discovery.collections
                }
                if unknown:
                    raise ValueError(
                        "Selected scan collections changed. Review the collection selection."
                    )
                issues = processed_tsv_issues(
                    (
                        item
                        for collection in discovery.collections
                        if not request.selected_collection_ids
                        or collection.id in request.selected_collection_ids
                        for item in collection.acquisitions
                    )
                )
                if issues:
                    raise ValueError("Invalid processed TSV import: " + "; ".join(issues[:10]))
            from mechscape.samples import mechanomics_folders

            afm_children = mechanomics_folders(base_dir)
            if len(afm_children) > 1:
                raise ValueError(
                    "Choose one AFM acquisition rather than merging separate sample coordinate frames"
                )
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        from mechscape.io.project_root import import_destination, publish_project

        try:
            destination = import_destination(source, sample_binding)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if destination.exists():
            detail = (
                "A project already exists at the destination. Choose a new project name for this import."
                if is_zarr_store(destination)
                else "The destination exists but is not a valid MechScape project. Choose another project name."
            )
            raise HTTPException(409, detail)
        destination_key = _key(destination)
        for active in context.srv.jobs.values():
            if (
                active.stage == "import"
                and active.status in ("queued", "running")
                and (active.metrics.get("destination") == str(destination))
            ):
                return {
                    "job_id": active.id,
                    "destination": str(destination),
                    "project_key": destination_key,
                }
        tilt_cfg = TiltMergeConfig(
            tiling_folder=tiling,
            overlap_handling=request.overlap_handling,
            use_gpu=request.use_gpu,
            apply_rotation=request.apply_rotation,
            tile_rotation_deg=request.tile_rotation_deg,
            output_resolution=request.output_resolution,
        )
        scan_cfg = ImportScansConfig(
            base_dir=base_dir,
            processed_dir=request.processed_dir if request.processing_mode == "jpk_tsv" else None,
            require_processed=request.processing_mode == "jpk_tsv",
            run_fitting=False,
            selected_collection_ids=request.selected_collection_ids,
            collection_overrides=request.collection_overrides,
        )
        job = context.srv.new_job(destination_key, "import")
        job.metrics = {
            "processing_mode": request.processing_mode,
            "processed_dir": str(request.processed_dir.resolve())
            if request.processed_dir and request.processing_mode == "jpk_tsv"
            else "",
            "destination": str(destination),
            "source_folder": str(source),
            "resumed": False,
            "current_step": "prepare",
            "step_index": 0,
            "steps": [
                {"id": "prepare", "label": "Prepare project", "status": "queued"},
                {"id": "tilt_merge", "label": "Merge tissue image", "status": "queued"},
                {"id": "import_scans", "label": "Import AFM scan collections", "status": "queued"},
            ],
        }
        if request.preprocessing_recipe:
            job.metrics["steps"].append(
                {"id": "preprocess", "label": "Process force curves", "status": "queued"}
            )
        for item in selected_modalities:
            job.metrics["steps"].append(
                {
                    "id": item["id"],
                    "label": f"Import {item['label']}: {item['name']}",
                    "status": "queued",
                }
            )

        def update_step(step_id: str, status: str, **details: Any) -> None:
            for index, step in enumerate(job.metrics["steps"]):
                if step["id"] == step_id:
                    step.update(status=status, **details)
                    job.metrics["current_step"] = step_id
                    job.metrics["step_index"] = index
                    break

        async def _work() -> None:
            import gc
            import shutil
            import time as _time
            import traceback
            from mechscape.io.store import MechStore
            from mechscape.application.imports.inspection import compatible_staging_path

            job.status = "running"
            update_step("prepare", "running")
            job.emit(message="Preparing the project", metrics=job.metrics)
            loop = asyncio.get_running_loop()
            working_path = destination
            publish_after = False
            store = None
            try:

                def prepare_store():
                    nonlocal working_path, publish_after
                    prior = compatible_staging_path(destination, source)
                    if prior is not None:
                        working_path = prior
                        opened = context.srv.open_store(prior)
                        resumed = True
                    else:
                        working_path = destination.with_name(
                            f".{destination.name}.importing-{job.id}.zarr"
                        )
                        opened = MechStore.create(working_path, sample_id)
                        context.srv.stores[str(working_path.resolve())] = opened
                        resumed = False
                    publish_after = True
                    recorded_source = str(opened.manifest.get("_import_source", ""))
                    if recorded_source and Path(recorded_source).resolve() != source:
                        raise ValueError(
                            "The existing project belongs to a different raw-data folder. Choose another project name."
                        )
                    opened.manifest["_import_source"] = str(source)
                    opened.manifest["_pipeline_config"] = {
                        "schema_version": "0.1",
                        "sample_id": sample_id,
                        "store_path": str(destination),
                        "tilt_merge": tilt_cfg.model_dump(mode="json"),
                        "import_scans": scan_cfg.model_dump(mode="json"),
                        "build_layer": None,
                        "import_qi": None,
                        "register": None,
                    }
                    opened.persist_attrs()
                    if sample_binding is not None:
                        document = context.document_for(opened)
                        document.sample_binding = sample_binding
                        context.save_document(opened, document)
                    return (opened, resumed)

                (store, resumed) = await asyncio.to_thread(prepare_store)
                job.metrics["resumed"] = resumed
                job.metrics["working_path"] = str(working_path)
                update_step("prepare", "done")
                job.emit(message="Project ready", metrics=job.metrics)
                stages = [
                    ("tilt_merge", context.load_stage_op("tilt_merge"), tilt_cfg),
                    ("import_scans", context.load_stage_op("import_scans"), scan_cfg),
                ]
                outcomes: list[dict[str, Any]] = []
                for step_id, operation, config in stages:
                    if job.cancel_requested:
                        job.status = "cancelled"
                        update_step(step_id, "cancelled")
                        break
                    update_step(step_id, "running")
                    job.emit(message=f"{step_id} started", metrics=job.metrics)
                    started = _time.monotonic()
                    try:
                        if step_id == "import_scans":

                            def report_scan(
                                current: int, total: int, collection_id: str, scan_id: str
                            ) -> None:

                                def emit_progress() -> None:
                                    update_step(
                                        "import_scans",
                                        "running",
                                        current=current,
                                        total=total,
                                        current_collection=collection_id,
                                        current_scan=scan_id,
                                    )
                                    job.emit(
                                        message=f"Importing scan {current} of {total}",
                                        metrics=job.metrics,
                                    )

                                loop.call_soon_threadsafe(emit_progress)

                            import inspect as _inspect

                            if "progress" in _inspect.signature(operation).parameters:
                                metrics = await asyncio.to_thread(
                                    lambda op=operation, cfg=config: op(
                                        store, cfg, force=False, progress=report_scan
                                    ),
                                )
                            else:
                                metrics = await asyncio.to_thread(
                                    lambda op=operation, cfg=config: op(store, cfg, force=False),
                                )
                        else:
                            metrics = await asyncio.to_thread(
                                lambda op=operation, cfg=config: op(store, cfg, force=False)
                            )
                    except Exception as exc:
                        seconds = round(_time.monotonic() - started, 2)
                        update_step(step_id, "failed", seconds=seconds)
                        outcomes.append({"stage": step_id, "status": "failed", "seconds": seconds})
                        raise RuntimeError(f"{step_id}: {exc}") from exc
                    seconds = round(_time.monotonic() - started, 2)
                    step_status = "skipped" if metrics.get("skipped") else "done"
                    update_step(step_id, step_status, seconds=seconds, metrics=metrics)
                    outcomes.append({"stage": step_id, "status": step_status, "seconds": seconds})
                    job.emit(message=f"{step_id} {step_status}", metrics=job.metrics)
                if job.status == "cancelled":
                    return
                if "mech" not in store.sdata.tables:
                    raise RuntimeError(
                        "import_scans completed without creating the measurement niche table"
                    )
                if request.preprocessing_recipe:
                    from mechscape.application.processing.curve_workflow import (
                        run_batch,
                        activate_run,
                    )

                    update_step("preprocess", "running")

                    def report_curves(**details):

                        def emit():
                            update_step("preprocess", "running", **details)
                            job.emit(metrics=job.metrics)

                        loop.call_soon_threadsafe(emit)

                    record = await asyncio.to_thread(
                        run_batch,
                        store,
                        base_dir,
                        request.preprocessing_recipe,
                        request.selected_collection_ids,
                        retention=request.raw_retention,
                        cancelled=lambda: job.cancel_requested,
                        progress=report_curves,
                        reuse_completed=True,
                    )
                    update_step(
                        "preprocess",
                        record["status"],
                        current=record["completed"],
                        total=record.get("total", record["completed"]),
                        failed=record["failed"],
                    )
                    if record["status"] == "cancelled":
                        job.status = "cancelled"
                        return
                    if record["status"] != "done":
                        raise RuntimeError(record.get("error", "Curve processing failed"))
                    await asyncio.to_thread(activate_run, store, record["id"])
                    outcomes.append(
                        {"stage": "preprocess", "status": "done", "run_id": record["id"]}
                    )
                from mechscape.application.imports.multimodal import import_modality

                for item in selected_modalities:
                    if job.cancel_requested:
                        job.status = "cancelled"
                        return
                    update_step(item["id"], "running")
                    job.emit(metrics=job.metrics)
                    try:
                        result = await asyncio.to_thread(
                            import_modality, store, item, cancelled=lambda: job.cancel_requested
                        )
                    except Exception:
                        update_step(item["id"], "cancelled" if job.cancel_requested else "failed")
                        if job.cancel_requested:
                            job.status = "cancelled"
                            return
                        raise
                    update_step(
                        item["id"], "skipped" if result.get("skipped") else "done", **result
                    )
                    outcomes.append(
                        {
                            "stage": "modality_import",
                            "source_id": item["id"],
                            "status": "skipped" if result.get("skipped") else "done",
                            **result,
                        }
                    )
                    job.emit(metrics=job.metrics)

                def finalize_store():
                    nonlocal store
                    store.manifest["last_run"] = {"stages": outcomes}
                    if publish_after:
                        staging_qc = store.qc_dir
                        destination_qc = destination.with_name(destination.stem + ".qc")
                        for runs in store.manifest.get("provenance", {}).values():
                            for record in runs:
                                metrics = record.get("metrics", {})
                                report = metrics.get("qc_report")
                                if report:
                                    metrics["qc_report"] = str(destination_qc / Path(report).name)
                        for step in job.metrics["steps"]:
                            metrics = step.get("metrics", {})
                            report = metrics.get("qc_report")
                            if report:
                                metrics["qc_report"] = str(destination_qc / Path(report).name)
                    store.persist_attrs()
                    if publish_after:
                        from mechscape.io.workspace import workspace_path

                        staging_workspace = workspace_path(working_path)
                        destination_workspace = workspace_path(destination)
                        if staging_workspace.exists() and destination_workspace.exists():
                            raise ValueError("A workspace already exists at the import destination")
                        context.srv.stores.pop(str(working_path.resolve()), None)
                        store = None
                        gc.collect()
                        working_path.rename(destination)
                        if staging_workspace.exists():
                            staging_workspace.rename(destination_workspace)
                        if staging_qc.exists() and (not destination_qc.exists()):
                            shutil.move(str(staging_qc), str(destination_qc))
                    final = (
                        context.srv.reload(str(destination.resolve()))
                        if str(destination.resolve()) in context.srv.stores
                        else context.srv.open_store(destination)
                    )
                    publish_project(final, destination.parent, sample_binding)
                    return final

                store = await asyncio.to_thread(finalize_store)
                summary = context._project_summary(store)
                job.metrics.update(
                    project_key=summary["key"],
                    project=summary,
                    n_sites=summary["n_sites"],
                    n_sites_with_values=summary["n_sites_with_values"],
                    channels=summary["channels"],
                    current_step="complete",
                    step_index=len(job.metrics["steps"]),
                )
                job.status = "done"
            except Exception as exc:
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                job.finished = _time.time()
                job.emit(message=f"import {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id, "destination": str(destination), "project_key": destination_key}

    context.start_raw_import = start_raw_import

    @app.get("/imports/{job_id}", dependencies=[Depends(auth)])
    def raw_import_status(job_id: str) -> dict:
        job = context.srv.jobs.get(job_id)
        if not job or job.stage != "import":
            raise HTTPException(404, "no such import")
        return job.to_dict()

    context.raw_import_status = raw_import_status

    @app.delete("/imports/{job_id}", dependencies=[Depends(auth)])
    def cancel_raw_import(job_id: str) -> dict:
        job = context.srv.jobs.get(job_id)
        if not job or job.stage != "import":
            raise HTTPException(404, "no such import")
        if job.status in ("queued", "running"):
            job.cancel_requested = True
            job.emit(message="Cancellation requested; the current stage will finish safely.")
        return job.to_dict()

    context.cancel_raw_import = cancel_raw_import
