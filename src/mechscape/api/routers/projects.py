from __future__ import annotations
from mechscape.api.context import _STAGE_CONFIGS, _key, _unkey, scan_catalog_json
from mechscape import __version__
import asyncio
from pathlib import Path
from typing import Any, Optional
from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse


def register_routes(app, context):
    auth = context.auth

    @app.get("/")
    def root() -> dict:
        return {
            "service": "mechscape-server",
            "version": __version__,
            "projects": [_key(k) for k in context.srv.stores],
        }

    context.root = root

    @app.post("/projects", dependencies=[Depends(auth)])
    def open_project(body: dict[str, Any]) -> dict:
        from mechscape.io.store import MechStore, is_zarr_store

        try:
            if body.get("project_yaml"):
                from mechscape.workflow.project import load_project
                from mechscape.io.project_root import root_document

                sample_document = root_document(body["project_yaml"])
                cfg = load_project(body["project_yaml"])
                path = cfg.store_path
                if not Path(path).exists():
                    if sample_document:
                        raise ValueError(
                            "The sample project's data store is missing; restore it before opening the project"
                        )
                    MechStore.create(path, cfg.sample_id)
                elif not is_zarr_store(path):
                    raise ValueError(
                        f"project store_path points at {path}, which already exists and is not a zarr store. Set store_path to a fresh '<sample>.mscape.zarr' path."
                    )
                store = context.srv.open_store(path)
                store.manifest.setdefault(
                    "_pipeline_config", cfg.model_dump(mode="json", by_alias=True)
                )
            elif body.get("store_path"):
                store = context.srv.open_store(body["store_path"])
            else:
                raise HTTPException(400, "need project_yaml or store_path")
        except HTTPException:
            raise
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if body.get("sample_manifest"):
            from mechscape.samples import bind_sample

            try:
                source = (
                    store.manifest.get("_import_source")
                    or (store.manifest.get("_pipeline_config", {}).get("import_scans") or {}).get(
                        "base_dir"
                    )
                    or store.path.parent
                )
                binding = bind_sample(
                    body["sample_manifest"], str(body.get("acquisition_id", "")), source
                )
                if str(store.path.resolve()) in context.srv.read_only_paths:
                    raise HTTPException(
                        409, "Create an editable copy before linking sample metadata"
                    )
                document = context.document_for(store)
                if (
                    document.sample_binding
                    and document.sample_binding.sample.id != binding.sample.id
                ):
                    raise HTTPException(409, "This project is already linked to a different sample")
                document.sample_binding = binding
                context.save_document(store, document)
            except (ValueError, OSError) as exc:
                raise HTTPException(400, str(exc)) from exc
        return context._project_summary(store)

    context.open_project = open_project

    @app.post("/projects/adopt", dependencies=[Depends(auth)])
    def adopt_sample_project(body: dict[str, Any]) -> dict:
        from mechscape.io.project_root import publish_project, sample_directory
        from mechscape.samples import bind_sample, source_path

        try:
            store = context.srv.open_store(body["store_path"])
            if str(store.path.resolve()) in context.srv.read_only_paths:
                raise HTTPException(409, "Create an editable copy before adopting a snapshot")
            if any(
                (
                    job.project == _key(store.path) and job.status in {"queued", "running"}
                    for job in context.srv.jobs.values()
                )
            ):
                raise HTTPException(
                    409, "Wait for this project's jobs to finish before adopting it"
                )
            binding = bind_sample(body["sample_manifest"], body["acquisition_id"])
            acquisition = next(
                (item for item in binding.sample.acquisitions if item.id == binding.acquisition_id)
            )
            source = source_path(Path(binding.dataset_root), acquisition.path)
            recorded = store.manifest.get("_import_source") or (
                store.manifest.get("_pipeline_config", {}).get("import_scans") or {}
            ).get("base_dir")
            if recorded and Path(recorded).resolve() != source:
                raise ValueError("Selected acquisition does not match this project's AFM source")
            if not recorded and store.path.parent.resolve() != source:
                raise ValueError("Choose a project belonging to the selected acquisition")
            document = context.document_for(store)
            if document.sample_binding and document.sample_binding.sample.id != binding.sample.id:
                raise ValueError("This project is already linked to a different sample")
            publish_project(store, sample_directory(source, binding), binding)
            return context._project_summary(store)
        except (KeyError, FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.adopt_sample_project = adopt_sample_project

    @app.post("/projects/from-folder", dependencies=[Depends(auth)])
    def project_from_folder(body: dict[str, Any]) -> dict:
        """Given a sample folder, migrate its ``*_OmicsLayer.yaml`` (if any) or
        scaffold + run a project from its ``tiling-*`` folder."""
        from mechscape.io.store import MechStore

        folder = Path(body["folder"])
        if not folder.is_dir():
            raise HTTPException(400, f"not a folder: {folder}")
        try:
            from mechscape.io.project_root import resolve_store
            from mechscape.io.store import is_zarr_store

            existing = resolve_store(folder)
            if is_zarr_store(existing):
                return context._project_summary(context.srv.open_store(existing))
            if (folder / "project.yaml").exists():
                return context.open_project({"project_yaml": str(folder / "project.yaml")})
            yamls = [
                y for y in sorted(folder.glob("*_OmicsLayer.yaml")) if ".backup_" not in y.name
            ]
            if yamls and (not body.get("fresh")):
                from mechscape.migrate import migrate_layer

                store = migrate_layer(yamls[0], overwrite=False)
            else:
                tilings = sorted(folder.glob("tiling-*"))
                tilings = [t for t in tilings if t.is_dir()]
                if not tilings:
                    raise ValueError("no *_OmicsLayer.yaml and no tiling-* folder here")
                from mechscape.workflow.project import project_template
                from mechscape.workflow.run import run_pipeline

                sid = folder.name
                cfg = project_template(sid, folder / f"{sid}.mscape.zarr", tilings[0], folder)
                if body.get("quick"):
                    cfg.tilt_merge.output_resolution = "quarter"
                cfg.registration = None
                run_pipeline(cfg)
                store = MechStore.open(cfg.store_path)
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        context.srv.stores[str(store.path.resolve())] = store
        return context._project_summary(store)

    context.project_from_folder = project_from_folder

    @app.get("/projects/{key}", dependencies=[Depends(auth)])
    def project(key: str) -> dict:
        return context._project_summary(context.srv.get_store(_unkey(key)))

    context.project = project

    @app.get("/projects/{key}/config", dependencies=[Depends(auth)])
    def get_config(key: str) -> dict:
        store = context.srv.get_store(_unkey(key))
        config = dict(store.manifest.get("_pipeline_config", {}))
        if not config.get("import_qi"):
            from mechscape.io.qi import qi_folder_candidates

            roots: list[Path] = []
            recorded_source = store.manifest.get("_import_source")
            if recorded_source:
                roots.append(Path(str(recorded_source)))
            build = config.get("build_layer")
            if isinstance(build, dict) and build.get("base_dir"):
                roots.append(Path(str(build["base_dir"])))
            roots.append(store.path.parent)
            candidates = []
            for root in roots:
                try:
                    if root.is_dir():
                        candidates = qi_folder_candidates(root)
                except OSError:
                    continue
                if candidates:
                    break
            if candidates:
                qi_folder = str(candidates[0])
                config["import_qi"] = {
                    "qi_folder": qi_folder,
                    "include_topography": True,
                    "include_processed": True,
                    "import_incomplete": True,
                }
                if isinstance(build, dict):
                    config["build_layer"] = {**build, "qi_folder": qi_folder}
        return config

    context.get_config = get_config

    @app.put("/projects/{key}/config", dependencies=[Depends(auth)])
    def put_config(key: str, body: dict) -> dict:
        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        store.manifest["_pipeline_config"] = body
        store.persist_attrs()
        return body

    context.put_config = put_config

    @app.post("/projects/{key}/stages/{name}/run", dependencies=[Depends(auth)])
    async def run_stage(key: str, name: str, body: Optional[dict] = None) -> dict:
        context.writable(key)
        if name not in _STAGE_CONFIGS:
            raise HTTPException(404, f"unknown stage {name!r}")
        path = _unkey(key)
        store = context.srv.get_store(path)
        op = context.load_stage_op(name)
        cfg_cls = _STAGE_CONFIGS[name]
        raw = (body or {}).get("config") or store.manifest.get("_pipeline_config", {}).get(name)
        if raw is None:
            raise HTTPException(400, f"no config for stage {name!r}")
        try:
            cfg = cfg_cls.model_validate(raw)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        job = context.srv.new_job(key, name)

        async def _work() -> None:
            if job.cancel_requested:
                job.status = "cancelled"
                job.finished = __import__("time").time()
                job.emit(message=f"{name} cancelled")
                return
            job.status = "running"
            job.emit(message=f"{name} started")
            try:
                asyncio.get_running_loop()
                metrics = await asyncio.to_thread(
                    lambda: op(store, cfg, force=bool((body or {}).get("force")))
                )
                if job.cancel_requested:
                    job.status = "cancelled"
                else:
                    job.metrics = metrics
                    job.status = "skipped" if metrics.get("skipped") else "done"
                    context.srv.reload(path)
            except Exception as exc:
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"{name} {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    context.run_stage = run_stage

    @app.get("/projects/{key}/scan-collections", dependencies=[Depends(auth)])
    def scan_collections(key: str, cs: str = "stage_um") -> dict:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        try:
            return scan_catalog_json(context.srv.get_store(_unkey(key)), cs)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.scan_collections = scan_collections

    @app.get(
        "/projects/{key}/qc/{stage}", response_class=HTMLResponse, dependencies=[Depends(auth)]
    )
    def qc(key: str, stage: str) -> Any:
        store = context.srv.get_store(_unkey(key))
        html = store.qc_dir / f"{stage}.html"
        if not html.exists():
            raise HTTPException(404, f"no QC report for {stage!r}")
        return HTMLResponse(html.read_text(encoding="utf-8"))

    context.qc = qc

    def _project_summary(store) -> dict:
        from mechscape.application.projects import summarize

        result = summarize(
            store, read_only=str(store.path.resolve()) in context.srv.read_only_paths
        ).model_dump()
        result["key"] = _key(store.path)
        return result

    context._project_summary = _project_summary
