"""
FastAPI app for the local web client.

    GET  /                              health + version
    POST /projects                      {project_yaml} | {config}  -> open/create store
    GET  /projects/{key}                store summary + provenance + last run
    GET  /projects/{key}/config         current stage configs
    PUT  /projects/{key}/config         replace stage configs
    POST /projects/{key}/stages/{name}/run   -> {job_id}    (background)
    GET  /projects/{key}/jobs/{job_id}       job status
    WS   /projects/{key}/jobs/{job_id}/ws    live progress
    GET  /projects/{key}/image?cs=stage_um|registered   PNG + X-Bounds header
    GET  /projects/{key}/sites               GeoJSON of measurement sites
    GET  /explore/interpolation/providers    interpolation plugin catalog
    POST /projects/{key}/interpolations      derive an interpolation layer
    POST /projects/{key}/register           {method, image_px, site_um, ...}
    GET  /projects/{key}/qc/{stage}          QC HTML

`key` is the url-safe base64 of the store path (so the client never builds paths).
localhost only; every request needs ``Authorization: Bearer <token>``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

from mechscape import __version__
from mechscape.preprocess.features import parameter_table, feature_catalog, project_lock
from mechscape.preprocess.config import (
    BuildLayerConfig,
    ImportQiConfig,
    ImportScansConfig,
    RegisterConfig,
    TiltMergeConfig,
)
from mechscape.server.state import (
    ServerState,
    coarsest_image_png,
    observation_matrix,
    qi_channel_range,
    qi_image_png,
    qi_rois_json,
    scan_catalog_json,
    scan_image_png,
    delete_sites,
    deleted_sites_json,
    reset_site_positions,
    restore_deleted_sites,
    scans_json,
    sites_geojson,
    update_site_positions,
)

_STAGE_CONFIGS = {
    "tilt_merge": TiltMergeConfig,
    "import_scans": ImportScansConfig,
    "build_layer": BuildLayerConfig,
    "import_qi": ImportQiConfig,
    "register": RegisterConfig,
}


def _load_stage_op(name: str):
    """Load scientific stage code only when the user starts that operation."""
    if name == "tilt_merge":
        from mechscape.preprocess.tilt_merge import tilt_merge

        return tilt_merge
    if name == "build_layer":
        from mechscape.preprocess.build_layer import build_layer

        return build_layer
    if name == "import_scans":
        from mechscape.preprocess.import_scans import import_scans

        return import_scans
    if name == "import_qi":
        from mechscape.preprocess.import_qi import import_qi

        return import_qi
    if name == "register":
        from mechscape.align.register import register

        return register
    raise KeyError(name)


def _key(path: str | Path) -> str:
    return base64.urlsafe_b64encode(str(Path(path).resolve()).encode()).decode().rstrip("=")


def _unkey(key: str) -> str:
    pad = "=" * (-len(key) % 4)
    return base64.urlsafe_b64decode(key + pad).decode()


def _exit_when_stream_closes(stream, exit_process=os._exit) -> None:
    """Exit when the owning desktop process closes its sidecar stdin pipe."""
    try:
        while stream.read(4096):
            pass
    except (OSError, ValueError):
        # A closed/broken ownership stream means the parent is gone as well.
        pass
    exit_process(0)


def _exit_when_process_exits(pid: int, exit_process=os._exit) -> None:
    """Windows: wait on the parent's process handle, then exit.

    A thread blocked in a synchronous read on an anonymous stdin pipe also
    blocks other calls that touch that handle (``GetFileType``/``isatty`` via
    library code), which deadlocks request handling on Windows.  Waiting on
    the parent process handle involves no shared file handle at all.
    """
    import ctypes
    from ctypes import wintypes

    synchronize = 0x00100000
    infinite = 0xFFFFFFFF
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        # The parent is already gone (or cannot be observed); never guess.
        if ctypes.get_last_error() == 87:  # ERROR_INVALID_PARAMETER: no such process
            exit_process(0)
        return
    try:
        kernel32.WaitForSingleObject(handle, infinite)
    finally:
        kernel32.CloseHandle(handle)
    exit_process(0)


def _start_parent_watchdog() -> None:
    """Tie an Electron-owned server to its parent's lifetime, including crashes."""
    if os.environ.get("MECHSCAPE_PARENT_PIPE") != "1":
        return
    if os.name == "nt":
        try:
            parent_pid = int(os.environ.get("MECHSCAPE_PARENT_PID", ""))
        except ValueError:
            return
        target, args = _exit_when_process_exits, (parent_pid,)
    else:
        target, args = _exit_when_stream_closes, (getattr(sys.stdin, "buffer", sys.stdin),)
    threading.Thread(
        target=target,
        args=args,
        name="mechscape-parent-watchdog",
        daemon=True,
    ).start()


def create_app(token: Optional[str] = None, static_dir: Optional[str | Path] = None):
    from fastapi import Cookie, Depends, FastAPI, HTTPException, Header, WebSocket
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import HTMLResponse, Response

    app = FastAPI(title="mechscape-server", version=__version__)
    app.state.token = token or secrets.token_urlsafe(24)
    app.state.srv = ServerState()

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )

    def auth(
        authorization: str = Header(""),
        token: str = "",
        mechscape_session: str = Cookie(""),
    ) -> None:
        # Electron uses an HttpOnly cookie; browser development can use bearer/query auth.
        if secrets.compare_digest(authorization, f"Bearer {app.state.token}"):
            return
        if mechscape_session and secrets.compare_digest(mechscape_session, app.state.token):
            return
        if token and secrets.compare_digest(token, app.state.token):
            return
        raise HTTPException(401, "bad or missing token")

    srv: ServerState = app.state.srv

    def writable(key: str) -> None:
        if str(Path(_unkey(key)).resolve()) in srv.read_only_paths:
            raise HTTPException(409, "snapshot is read-only; create an editable copy first")

    def save_document(store, document) -> None:
        from mechscape.io.workspace import save_workspace

        save_workspace(store.path, document)

    def document_for(store):
        from mechscape.io.workspace import load_workspace

        return load_workspace(store.path)

    # ------------------------------------------------------------------ #
    @app.get("/")
    def root() -> dict:
        return {"service": "mechscape-server", "version": __version__,
                "projects": [_key(k) for k in srv.stores]}

    # Plugin packages are metadata-only here. Third-party code never enters the
    # sidecar; execution routes must remain absent until native sandboxes exist.
    @app.get("/plugins", dependencies=[Depends(auth)])
    def list_plugins() -> dict:
        from mechscape.plugins.manager import PluginManager, sandbox_status
        from mechscape.plugins.builtin import builtin_catalog

        return {"plugins": builtin_catalog() + PluginManager().list_installed(), "sandbox": sandbox_status()}

    @app.post("/plugins", dependencies=[Depends(auth)])
    def install_plugin(body: dict) -> dict:
        from mechscape.plugins.manager import PluginManager

        path = str(body.get("path", "")).strip()
        if not path:
            raise HTTPException(422, "choose a local plugin package")
        try:
            return PluginManager().install(path)
        except FileExistsError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/plugins/{plugin_id}/{version}", dependencies=[Depends(auth)])
    def remove_plugin(plugin_id: str, version: str) -> dict:
        from mechscape.plugins.manager import PluginManager

        try:
            PluginManager().remove(plugin_id, version)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"removed": True}

    @app.get("/projects/{key}/plugins", dependencies=[Depends(auth)])
    def project_plugins(key: str) -> dict:
        from mechscape.plugins.manager import PluginManager, sandbox_status
        from mechscape.plugins.builtin import builtin_catalog

        store = srv.get_store(_unkey(key))
        document = document_for(store)
        installed = builtin_catalog() + PluginManager().list_installed()
        identities = {f"{item['id']}@{item['version']}" for item in installed}
        return {
            "enabled": document.enabled_plugins,
            "dependencies": [item.model_dump() for item in document.plugin_dependencies],
            "missing": [item.model_dump() for item in document.plugin_dependencies
                        if f"{item.id}@{item.version}" not in identities],
            "sandbox": sandbox_status(),
        }

    @app.put("/projects/{key}/plugins/{plugin_id}/{version}", dependencies=[Depends(auth)])
    def configure_project_plugin(key: str, plugin_id: str, version: str, body: dict) -> dict:
        from mechscape.plugins.manager import PluginManager

        writable(key)
        store = srv.get_store(_unkey(key))
        identity = f"{plugin_id}@{version}"
        enabled = body.get("enabled")
        if type(enabled) is not bool:
            raise HTTPException(422, "enabled must be a boolean")
        if enabled:
            try:
                plugin = PluginManager().describe(plugin_id, version)
            except (OSError, ValueError) as exc:
                raise HTTPException(404, "plugin version is not installed") from exc
            if not plugin["compatible"]:
                raise HTTPException(409, "plugin API version is incompatible")
            if not plugin["execution_available"]:
                raise HTTPException(409, plugin["health_reason"])
        document = document_for(store)
        document.enabled_plugins = [item for item in document.enabled_plugins if item.split("@", 1)[0] != plugin_id]
        if enabled:
            document.enabled_plugins.append(identity)
        save_document(store, document)
        return {"enabled": document.enabled_plugins}

    @app.get("/projects/{key}/modalities", dependencies=[Depends(auth)])
    def modality_catalog(key: str) -> dict:
        store = srv.get_store(_unkey(key))
        return {"layers": [item.model_dump() for item in document_for(store).modality_layers]}

    @app.post("/projects/{key}/modalities/spatial-transcriptomics/inspect", dependencies=[Depends(auth)])
    def inspect_spatial_transcriptomics(key: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import inspect_source

        srv.get_store(_unkey(key))
        try:
            return inspect_source(str(body.get("path", "")))
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/projects/{key}/modalities/spatial-transcriptomics", dependencies=[Depends(auth)])
    async def import_spatial_transcriptomics(key: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import import_source

        writable(key)
        store = srv.get_store(_unkey(key))
        source = str(body.get("path", "")).strip()
        if not source:
            raise HTTPException(422, "choose a spatial transcriptomics folder")
        job = srv.new_job(key, "spatial_transcriptomics_import")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="importing sparse counts and spot coordinates")
            try:
                loop = asyncio.get_running_loop()
                layer = await loop.run_in_executor(
                    None, lambda: import_source(store, source, cancelled=lambda: job.cancel_requested)
                )
                job.status = "done"
                job.metrics = {"layer": layer.model_dump(), "layer_id": layer.id}
            except Exception as exc:  # noqa: BLE001
                job.status = "cancelled" if job.cancel_requested else "failed"
                job.error = str(exc)
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"spatial transcriptomics import {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    @app.post("/projects/{key}/modalities/scils/inspect", dependencies=[Depends(auth)])
    def inspect_scils(key: str, body: dict) -> dict:
        from mechscape.io.scils import inspect_source
        srv.get_store(_unkey(key))
        try:
            return inspect_source(str(body.get("path", "")))
        except (OSError, ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/projects/{key}/modalities/scils", dependencies=[Depends(auth)])
    async def import_scils(key: str, body: dict) -> dict:
        from mechscape.io.scils import inspect_source
        from mechscape.server.multimodal_import import import_modality
        import hashlib
        writable(key)
        store = srv.get_store(_unkey(key))
        try:
            inspection = await asyncio.to_thread(inspect_source, str(body.get("path", "")))
        except (OSError, ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if any(job.project == key and job.status in {"queued", "running"} for job in srv.jobs.values()):
            raise HTTPException(409, "Wait for this project's active job before importing SCiLS data")
        source = {"path": inspection["source"], "name": inspection["name"], "modality": "spatial_metabolomics",
            "relationship": "unknown", "id": hashlib.sha256(f"spatial_metabolomics:{inspection['source']}".encode()).hexdigest()[:16]}
        job = srv.new_job(key, "spatial_metabolomics_import")
        async def work():
            import time
            job.status = "running"
            job.emit(message="Importing SCiLS spectra and validating spot IDs")
            try:
                def run():
                    with project_lock(store):
                        return import_modality(store, source, cancelled=lambda: job.cancel_requested)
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

    @app.get("/projects/{key}/modalities/{layer_id}/ion", dependencies=[Depends(auth)])
    def modality_ion(key: str, layer_id: str, q: str, tolerance_ppm: float = 10, limit: int = 20000) -> dict:
        from mechscape.io.scils import ion_values
        if not 1 <= limit <= 20000:
            raise HTTPException(422, "limit must be 1..20000")
        store = srv.get_store(_unkey(key))
        layer = next((item for item in document_for(store).modality_layers if item.id == layer_id), None)
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            return ion_values(store, layer, q, tolerance_ppm=tolerance_ppm, limit=limit)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/projects/{key}/modalities/{layer_id}/gene", dependencies=[Depends(auth)])
    def modality_gene(key: str, layer_id: str, q: str, limit: int = 5000) -> dict:
        from mechscape.io.spatial_transcriptomics import gene_values

        if not 1 <= limit <= 20000:
            raise HTTPException(422, "limit must be 1..20000")
        store = srv.get_store(_unkey(key))
        layer = next((item for item in document_for(store).modality_layers if item.id == layer_id), None)
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            return gene_values(store, layer, q, limit=limit)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/projects/{key}/modalities/{layer_id}/spots", dependencies=[Depends(auth)])
    def modality_spots(key: str, layer_id: str, offset: int = 0, limit: int = 20000, frame: str = "source") -> dict:
        from mechscape.io.spatial_transcriptomics import spot_observations

        if offset < 0 or not 1 <= limit <= 20000:
            raise HTTPException(422, "offset must be non-negative and limit must be 1..20000")
        store = srv.get_store(_unkey(key))
        layer = next((item for item in document_for(store).modality_layers if item.id == layer_id), None)
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            return spot_observations(store, layer, offset=offset, limit=limit, frame=frame)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/projects/{key}/modalities/{layer_id}/registration/preview", dependencies=[Depends(auth)])
    def preview_spatial_registration(key: str, layer_id: str, body: dict) -> dict:
        from uuid import uuid4

        from mechscape.io.spatial_transcriptomics import registration_preview

        store = srv.get_store(_unkey(key))
        layer = next((item for item in document_for(store).modality_layers if item.id == layer_id), None)
        if layer is None:
            raise HTTPException(404, "modality layer not found")
        try:
            candidate = registration_preview(layer, body.get("source_points_px", []), body.get("target_points_um", []), method=body.get("method", "affine"), affine=body.get("affine"), smoothing=float(body.get("smoothing", 0)))
            from mechscape.io.spatial_transcriptomics import spot_observations, map_registration_points
            import numpy as np
            source_spots = spot_observations(store, layer, limit=20000)["spots"]
            mapped = map_registration_points(candidate, np.array([[spot["x"], spot["y"]] for spot in source_spots]).reshape(-1, 2))
            candidate["preview_spots"] = [{"barcode": spot["barcode"], "x": float(point[0]), "y": float(point[1])} for spot, point in zip(source_spots, mapped)]
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        candidate_id = uuid4().hex
        response = {**candidate, "candidate_id": candidate_id, "project_key": key, "layer_id": layer_id}
        # Commit only needs the transform. Live previews must not retain every
        # projected spot array or grow the temporary candidate cache unbounded.
        srv.registration_candidates[candidate_id] = {
            name: value for name, value in response.items() if name != "preview_spots"
        }
        while len(srv.registration_candidates) > 32:
            srv.registration_candidates.pop(next(iter(srv.registration_candidates)), None)
        return response

    @app.post("/projects/{key}/modalities/{layer_id}/registration/commit", dependencies=[Depends(auth)])
    def commit_spatial_registration(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import commit_registration

        writable(key)
        candidate_id = str(body.get("candidate_id", ""))
        candidate = srv.registration_candidates.get(candidate_id)
        if candidate is None or candidate.get("project_key") != key or candidate.get("layer_id") != layer_id:
            raise HTTPException(404, "registration preview expired or belongs to another layer")
        try:
            layer = commit_registration(srv.get_store(_unkey(key)), layer_id, candidate)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        srv.registration_candidates.pop(candidate_id, None)
        return layer.model_dump()

    @app.post("/projects/{key}/modalities/{layer_id}/registration/activate", dependencies=[Depends(auth)])
    def activate_spatial_registration(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.spatial_transcriptomics import activate_registration

        writable(key)
        transform_id = body.get("transform_id")
        if transform_id is not None and not isinstance(transform_id, str):
            raise HTTPException(422, "transform_id must be a string or null")
        try:
            layer = activate_registration(srv.get_store(_unkey(key)), layer_id, transform_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return layer.model_dump()

    @app.get("/projects/{key}/modalities/{layer_id}/reference-image", dependencies=[Depends(auth)])
    def modality_reference_image(key: str, layer_id: str):
        from fastapi.responses import FileResponse

        store = srv.get_store(_unkey(key))
        layer = next((item for item in document_for(store).modality_layers if item.id == layer_id), None)
        if layer is None or layer.modality != "spatial_transcriptomics":
            raise HTTPException(404, "spatial transcriptomics layer not found")
        path = Path(str(layer.metadata.get("reference_image") or ""))
        if path.suffix.lower() != ".png" or not path.is_file() or path.stat().st_size > 50 * 1024 * 1024:
            raise HTTPException(404, "reference image is unavailable")
        return FileResponse(path, media_type="image/png")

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
                        raise ValueError("The sample project's data store is missing; restore it before opening the project")
                    MechStore.create(path, cfg.sample_id)
                elif not is_zarr_store(path):
                    raise ValueError(
                        f"project store_path points at {path}, which already exists and is not a "
                        f"zarr store. Set store_path to a fresh '<sample>.mscape.zarr' path."
                    )
                store = srv.open_store(path)
                store.manifest.setdefault(
                    "_pipeline_config", cfg.model_dump(mode="json", by_alias=True)
                )
            elif body.get("store_path"):
                store = srv.open_store(body["store_path"])
            else:
                raise HTTPException(400, "need project_yaml or store_path")
        except HTTPException:
            raise
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if body.get("sample_manifest"):
            from mechscape.samples import bind_sample
            try:
                source = store.manifest.get("_import_source") or (store.manifest.get("_pipeline_config", {}).get("import_scans") or {}).get("base_dir") or store.path.parent
                binding = bind_sample(body["sample_manifest"], str(body.get("acquisition_id", "")), source)
                if str(store.path.resolve()) in srv.read_only_paths:
                    raise HTTPException(409, "Create an editable copy before linking sample metadata")
                document = document_for(store)
                if document.sample_binding and document.sample_binding.sample.id != binding.sample.id:
                    raise HTTPException(409, "This project is already linked to a different sample")
                document.sample_binding = binding
                save_document(store, document)
            except (ValueError, OSError) as exc:
                raise HTTPException(400, str(exc)) from exc
        return _project_summary(store)

    @app.post("/projects/adopt", dependencies=[Depends(auth)])
    def adopt_sample_project(body: dict[str, Any]) -> dict:
        from mechscape.io.project_root import publish_project, sample_directory
        from mechscape.samples import bind_sample, source_path

        try:
            store = srv.open_store(body["store_path"])
            if str(store.path.resolve()) in srv.read_only_paths:
                raise HTTPException(409, "Create an editable copy before adopting a snapshot")
            if any(job.project == _key(store.path) and job.status in {"queued", "running"} for job in srv.jobs.values()):
                raise HTTPException(409, "Wait for this project's jobs to finish before adopting it")
            binding = bind_sample(body["sample_manifest"], body["acquisition_id"])
            acquisition = next(item for item in binding.sample.acquisitions if item.id == binding.acquisition_id)
            source = source_path(Path(binding.dataset_root), acquisition.path)
            recorded = store.manifest.get("_import_source") or (store.manifest.get("_pipeline_config", {}).get("import_scans") or {}).get("base_dir")
            if recorded and Path(recorded).resolve() != source:
                raise ValueError("Selected acquisition does not match this project's AFM source")
            if not recorded and store.path.parent.resolve() != source:
                raise ValueError("Choose a project belonging to the selected acquisition")
            document = document_for(store)
            if document.sample_binding and document.sample_binding.sample.id != binding.sample.id:
                raise ValueError("This project is already linked to a different sample")
            publish_project(store, sample_directory(source, binding), binding)
            return _project_summary(store)
        except (KeyError, FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/snapshots/open", dependencies=[Depends(auth)])
    def open_snapshot(body: dict[str, Any]) -> dict:
        from mechscape.io.snapshot import extract_snapshot

        source = Path(str(body.get("path", ""))).expanduser()
        if source.suffix.lower() != ".mscape":
            raise HTTPException(400, "snapshot path must end in .mscape")
        editable = bool(body.get("editable"))
        destination = body.get("destination")
        if editable and not destination:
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
            store = srv.open_store(store_path)
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        resolved = str(store.path.resolve())
        if editable:
            srv.read_only_paths.discard(resolved)
        else:
            srv.read_only_paths.add(resolved)
        return _project_summary(store)

    # ---- filesystem picker ------------------------------------------- #
    @app.get("/fs/roots", dependencies=[Depends(auth)])
    def fs_roots_ep() -> dict:
        from mechscape.server.fs import fs_roots

        return fs_roots()

    @app.get("/fs", dependencies=[Depends(auth)])
    def fs_list(path: str) -> dict:
        from mechscape.server.fs import list_dir

        try:
            return list_dir(path)
        except (FileNotFoundError, NotADirectoryError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---- guided raw-data import -------------------------------------- #
    @app.post("/imports/discover", dependencies=[Depends(auth)])
    async def discover_sample_import(body: dict[str, Any]) -> dict:
        from mechscape.server.contracts import ImportInspectRequest
        from mechscape.server.multimodal_import import discover
        try:
            request = ImportInspectRequest.model_validate(body)
            return await asyncio.to_thread(discover, request.source_folder,
                sample_manifest=request.sample_manifest, acquisition_id=request.acquisition_id)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/projects/{key}/imports/modalities", dependencies=[Depends(auth)])
    async def import_sample_modalities(key: str, body: dict[str, Any]) -> dict:
        from mechscape.server.contracts import ImportInspectRequest
        from mechscape.server.multimodal_import import discover, selected_sources, import_modality
        writable(key)
        store = srv.get_store(_unkey(key))
        try:
            request = ImportInspectRequest.model_validate(body)
            discovery = await asyncio.to_thread(discover, request.sample_folder or request.source_folder,
                sample_manifest=request.sample_manifest, acquisition_id=request.acquisition_id)
            selected = selected_sources(discovery, request.selected_modality_ids)
            recorded = store.manifest.get("_import_source")
            if recorded and Path(recorded).resolve() not in {Path(item["path"]).resolve() for item in discovery["mechanomics_sources"]}:
                raise ValueError("The selected sample does not belong to this project's mechanomics acquisition")
            if not selected:
                raise ValueError("Select at least one omics source to import")
            if any(job.project == key and job.status in {"queued", "running"} for job in srv.jobs.values()):
                raise ValueError("Wait for this project's active job before importing additional omics")
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        job = srv.new_job(key, "import")
        job.metrics = {"destination": str(store.path), "steps": [
            {"id": item["id"], "label": f"Import {item['label']}: {item['name']}", "status": "queued"} for item in selected]}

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
                            return import_modality(store, item, cancelled=lambda: job.cancel_requested)
                    result = await asyncio.to_thread(run)
                    step.update(status="skipped" if result.get("skipped") else "done", **result)
                    job.emit(metrics=job.metrics)
                job.metrics.update(project=_project_summary(store), project_key=key)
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

    @app.post("/imports/inspect", dependencies=[Depends(auth)])
    async def inspect_raw_import(body: dict[str, Any]) -> dict:
        from mechscape.server.contracts import ImportInspectRequest
        from mechscape.server.import_wizard import inspect_import

        try:
            request = ImportInspectRequest.model_validate(body)
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                None,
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

    @app.post("/imports", dependencies=[Depends(auth)])
    async def start_raw_import(body: dict[str, Any]) -> dict:
        from mechscape.io.store import is_zarr_store
        from mechscape.server.contracts import ImportStartRequest
        from mechscape.server.import_wizard import validate_raw_folder, validate_sample_id

        try:
            request = ImportStartRequest.model_validate(body)
            source = request.source_folder.expanduser().resolve()
            tiling = request.tiling_folder.expanduser().resolve()
            base_dir = request.base_dir.expanduser().resolve()
            from mechscape.server.multimodal_import import discover, selected_sources
            selected_modalities = []
            if request.selected_modality_ids:
                discovery = await asyncio.to_thread(discover, request.sample_folder or source,
                    sample_manifest=request.sample_manifest, acquisition_id=request.acquisition_id)
                if base_dir not in {Path(item["path"]).resolve() for item in discovery["mechanomics_sources"]}:
                    raise ValueError("The AFM acquisition is outside the selected sample")
                selected_modalities = selected_sources(discovery, request.selected_modality_ids)
            sample_id = validate_sample_id(request.sample_id)
            from mechscape.samples import bind_sample
            from mechscape.io.project_root import binding_for_source
            sample_binding = bind_sample(request.sample_manifest, request.acquisition_id, base_dir) if request.sample_manifest else binding_for_source(base_dir)
            if sample_binding and source != base_dir:
                raise ValueError("Choose the selected AFM acquisition as the raw source folder")
            if request.preprocessing_recipe is not None:
                if request.processing_mode == "jpk_tsv":
                    raise ValueError("JPK TSV import skips native force-curve processing; remove the preprocessing recipe")
                from mechscape.preprocess.recipes import recipe_issues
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
                    raise ValueError("No raw JPK acquisitions are available to match processed TSVs")
                unknown = set(request.selected_collection_ids) - {collection.id for collection in discovery.collections}
                if unknown:
                    raise ValueError("Selected scan collections changed. Review the collection selection.")
                issues = processed_tsv_issues(item for collection in discovery.collections
                    if not request.selected_collection_ids or collection.id in request.selected_collection_ids
                    for item in collection.acquisitions)
                if issues:
                    raise ValueError("Invalid processed TSV import: " + "; ".join(issues[:10]))
            from mechscape.samples import mechanomics_folders
            afm_children = mechanomics_folders(base_dir)
            if len(afm_children) > 1:
                raise ValueError("Choose one AFM acquisition rather than merging separate sample coordinate frames")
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
        for active in srv.jobs.values():
            if (
                active.stage == "import"
                and active.status in ("queued", "running")
                and active.metrics.get("destination") == str(destination)
            ):
                return {"job_id": active.id, "destination": str(destination), "project_key": destination_key}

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
        job = srv.new_job(destination_key, "import")
        job.metrics = {
            "processing_mode": request.processing_mode,
            "processed_dir": str(request.processed_dir.resolve()) if request.processed_dir and request.processing_mode == "jpk_tsv" else "",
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
            job.metrics["steps"].append({"id": "preprocess", "label": "Process force curves", "status": "queued"})
        for item in selected_modalities:
            job.metrics["steps"].append({"id": item["id"], "label": f"Import {item['label']}: {item['name']}", "status": "queued"})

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
            from mechscape.server.import_wizard import compatible_staging_path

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
                        opened = srv.open_store(prior)
                        resumed = True
                    else:
                        working_path = destination.with_name(
                            f".{destination.name}.importing-{job.id}.zarr"
                        )
                        opened = MechStore.create(working_path, sample_id)
                        srv.stores[str(working_path.resolve())] = opened
                        resumed = False
                    publish_after = True

                    recorded_source = str(opened.manifest.get("_import_source", ""))
                    if recorded_source and Path(recorded_source).resolve() != source:
                        raise ValueError(
                            "The existing project belongs to a different raw-data folder. "
                            "Choose another project name."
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
                        document = document_for(opened)
                        document.sample_binding = sample_binding
                        save_document(opened, document)
                    return opened, resumed

                store, resumed = await loop.run_in_executor(None, prepare_store)
                job.metrics["resumed"] = resumed
                job.metrics["working_path"] = str(working_path)
                update_step("prepare", "done")
                job.emit(message="Project ready", metrics=job.metrics)

                stages = [
                    ("tilt_merge", _load_stage_op("tilt_merge"), tilt_cfg),
                    ("import_scans", _load_stage_op("import_scans"), scan_cfg),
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
                            def report_scan(current: int, total: int, collection_id: str, scan_id: str) -> None:
                                def emit_progress() -> None:
                                    update_step(
                                        "import_scans", "running", current=current,
                                        total=total, current_collection=collection_id,
                                        current_scan=scan_id,
                                    )
                                    job.emit(message=f"Importing scan {current} of {total}", metrics=job.metrics)

                                loop.call_soon_threadsafe(emit_progress)
                            import inspect as _inspect
                            if "progress" in _inspect.signature(operation).parameters:
                                metrics = await loop.run_in_executor(
                                    None,
                                    lambda op=operation, cfg=config: op(
                                        store, cfg, force=False, progress=report_scan
                                    ),
                                )
                            else:
                                metrics = await loop.run_in_executor(
                                    None, lambda op=operation, cfg=config: op(store, cfg, force=False)
                                )
                        else:
                            metrics = await loop.run_in_executor(
                                None, lambda op=operation, cfg=config: op(store, cfg, force=False)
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
                    raise RuntimeError("import_scans completed without creating the measurement niche table")
                if request.preprocessing_recipe:
                    from mechscape.preprocess.curve_workflow import run_batch, activate_run
                    update_step("preprocess", "running")
                    def report_curves(**details):
                        def emit():
                            update_step("preprocess", "running", **details)
                            job.emit(metrics=job.metrics)
                        loop.call_soon_threadsafe(emit)
                    record = await asyncio.to_thread(run_batch, store, base_dir, request.preprocessing_recipe,
                        request.selected_collection_ids, retention=request.raw_retention,
                        cancelled=lambda: job.cancel_requested, progress=report_curves, reuse_completed=True)
                    update_step("preprocess", record["status"], current=record["completed"], total=record.get("total", record["completed"]), failed=record["failed"])
                    if record["status"] == "cancelled":
                        job.status = "cancelled"
                        return
                    if record["status"] != "done":
                        raise RuntimeError(record.get("error", "Curve processing failed"))
                    await asyncio.to_thread(activate_run, store, record["id"])
                    outcomes.append({"stage": "preprocess", "status": "done", "run_id": record["id"]})

                from mechscape.server.multimodal_import import import_modality
                for item in selected_modalities:
                    if job.cancel_requested:
                        job.status = "cancelled"
                        return
                    update_step(item["id"], "running")
                    job.emit(metrics=job.metrics)
                    try:
                        result = await asyncio.to_thread(import_modality, store, item, cancelled=lambda: job.cancel_requested)
                    except Exception:
                        update_step(item["id"], "cancelled" if job.cancel_requested else "failed")
                        if job.cancel_requested:
                            job.status = "cancelled"
                            return
                        raise
                    update_step(item["id"], "skipped" if result.get("skipped") else "done", **result)
                    outcomes.append({"stage": "modality_import", "source_id": item["id"], "status": "skipped" if result.get("skipped") else "done", **result})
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
                    # Stage writers already saved element metadata. Finalization
                    # changes only root provenance; avoid a quadratic image walk.
                    store.persist_attrs()
                    if publish_after:
                        from mechscape.io.workspace import workspace_path
                        staging_workspace = workspace_path(working_path)
                        destination_workspace = workspace_path(destination)
                        if staging_workspace.exists() and destination_workspace.exists():
                            raise ValueError("A workspace already exists at the import destination")
                        srv.stores.pop(str(working_path.resolve()), None)
                        store = None
                        gc.collect()
                        working_path.rename(destination)
                        if staging_workspace.exists():
                            staging_workspace.rename(destination_workspace)
                        if staging_qc.exists() and not destination_qc.exists():
                            shutil.move(str(staging_qc), str(destination_qc))
                    final = srv.reload(str(destination.resolve())) if str(destination.resolve()) in srv.stores else srv.open_store(destination)
                    publish_project(final, destination.parent, sample_binding)
                    return final

                store = await loop.run_in_executor(None, finalize_store)
                summary = _project_summary(store)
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
            except Exception as exc:  # noqa: BLE001
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                job.finished = _time.time()
                job.emit(message=f"import {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id, "destination": str(destination), "project_key": destination_key}

    @app.get("/imports/{job_id}", dependencies=[Depends(auth)])
    def raw_import_status(job_id: str) -> dict:
        job = srv.jobs.get(job_id)
        if not job or job.stage != "import":
            raise HTTPException(404, "no such import")
        return job.to_dict()

    @app.delete("/imports/{job_id}", dependencies=[Depends(auth)])
    def cancel_raw_import(job_id: str) -> dict:
        job = srv.jobs.get(job_id)
        if not job or job.stage != "import":
            raise HTTPException(404, "no such import")
        if job.status in ("queued", "running"):
            job.cancel_requested = True
            job.emit(message="Cancellation requested; the current stage will finish safely.")
        return job.to_dict()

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
                return _project_summary(srv.open_store(existing))
            if (folder / "project.yaml").exists():
                return open_project({"project_yaml": str(folder / "project.yaml")})
            yamls = [
                y for y in sorted(folder.glob("*_OmicsLayer.yaml")) if ".backup_" not in y.name
            ]
            if yamls and not body.get("fresh"):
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
                cfg = project_template(
                    sid, folder / f"{sid}.mscape.zarr", tilings[0], folder
                )
                if body.get("quick"):
                    cfg.tilt_merge.output_resolution = "quarter"
                cfg.registration = None
                run_pipeline(cfg)
                store = MechStore.open(cfg.store_path)
        except (FileNotFoundError, ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        srv.stores[str(store.path.resolve())] = store
        return _project_summary(store)

    @app.get("/projects/{key}", dependencies=[Depends(auth)])
    def project(key: str) -> dict:
        return _project_summary(srv.get_store(_unkey(key)))

    @app.get("/projects/{key}/config", dependencies=[Depends(auth)])
    def get_config(key: str) -> dict:
        store = srv.get_store(_unkey(key))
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

    @app.put("/projects/{key}/config", dependencies=[Depends(auth)])
    def put_config(key: str, body: dict) -> dict:
        writable(key)
        store = srv.get_store(_unkey(key))
        store.manifest["_pipeline_config"] = body
        store.persist_attrs()
        return body

    @app.post("/projects/{key}/stages/{name}/run", dependencies=[Depends(auth)])
    async def run_stage(key: str, name: str, body: Optional[dict] = None) -> dict:
        writable(key)
        if name not in _STAGE_CONFIGS:
            raise HTTPException(404, f"unknown stage {name!r}")
        path = _unkey(key)
        store = srv.get_store(path)
        op = _load_stage_op(name)
        cfg_cls = _STAGE_CONFIGS[name]
        raw = (body or {}).get("config") or store.manifest.get("_pipeline_config", {}).get(name)
        if raw is None:
            raise HTTPException(400, f"no config for stage {name!r}")
        try:
            cfg = cfg_cls.model_validate(raw)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        job = srv.new_job(key, name)

        async def _work() -> None:
            if job.cancel_requested:
                job.status = "cancelled"
                job.finished = __import__("time").time()
                job.emit(message=f"{name} cancelled")
                return
            job.status = "running"
            job.emit(message=f"{name} started")
            try:
                loop = asyncio.get_running_loop()
                metrics = await loop.run_in_executor(
                    None, lambda: op(store, cfg, force=bool((body or {}).get("force")))
                )
                if job.cancel_requested:
                    job.status = "cancelled"
                else:
                    job.metrics = metrics
                    job.status = "skipped" if metrics.get("skipped") else "done"
                    srv.reload(path)
            except Exception as exc:  # noqa: BLE001
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"{name} {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    @app.get("/projects/{key}/jobs/{job_id}", dependencies=[Depends(auth)])
    def job_status(key: str, job_id: str) -> dict:
        job = srv.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        return job.to_dict()

    @app.get("/projects/{key}/jobs", dependencies=[Depends(auth)])
    def project_jobs(key: str) -> list[dict]:
        srv.get_store(_unkey(key))
        return [job.to_dict() for job in reversed(list(srv.jobs.values())) if job.project == key]

    @app.delete("/projects/{key}/jobs/{job_id}", dependencies=[Depends(auth)])
    def cancel_job(key: str, job_id: str) -> dict:
        job = srv.jobs.get(job_id)
        if not job or job.project != key:
            raise HTTPException(404, "no such job")
        if job.status not in ("queued", "running"):
            return job.to_dict()
        job.cancel_requested = True
        job.emit(message=f"cancellation requested for {job.stage}")
        return job.to_dict()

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
        job = srv.jobs.get(job_id)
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

    @app.get("/projects/{key}/image", dependencies=[Depends(auth)])
    def image(key: str, cs: str = "stage_um") -> Response:
        store = srv.get_store(_unkey(key))
        if "tissue" not in store.sdata.images:
            raise HTTPException(
                404,
                "This project has no tissue image. AFM scans and derived layers remain available.",
            )
        png, meta = coarsest_image_png(store, cs)
        return Response(
            png, media_type="image/png",
            headers={"X-Image-Meta": json.dumps(meta), "Access-Control-Expose-Headers": "X-Image-Meta"},
        )

    @app.get("/projects/{key}/sites", dependencies=[Depends(auth)])
    def sites(
        key: str,
        collection_id: str = "",
        frequency_hz: Optional[float] = None,
        bbox: str = "",
        channels: str = "",
        limit: int = 100_000,
    ) -> dict:
        if not 1 <= limit <= 100_000:
            raise HTTPException(400, "limit must be 1..100000")
        parsed_bbox = None
        if bbox:
            try:
                parsed_bbox = tuple(float(item) for item in bbox.split(","))
                if len(parsed_bbox) != 4:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "bbox must be x0,y0,x1,y1") from exc
        try:
            requested_channels = [
                item.strip() for item in channels.split(",") if item.strip()
            ] or None
            return sites_geojson(
                srv.get_store(_unkey(key)), collection_id=collection_id,
                frequency_hz=frequency_hz, bbox=parsed_bbox,
                channels=requested_channels, limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---- linked whole-slide / OME microscopy ------------------------- #
    @app.get("/registration/providers", dependencies=[Depends(auth)])
    def registration_providers() -> dict:
        from mechscape.align.auto_registration import provider_catalog

        return {"providers": provider_catalog()}

    @app.get("/projects/{key}/microscopy", dependencies=[Depends(auth)])
    def microscopy_catalog(key: str) -> dict:
        from mechscape.io.microscopy import catalog_json

        return catalog_json(srv.get_store(_unkey(key)))

    @app.post("/projects/{key}/microscopy/inspect", dependencies=[Depends(auth)])
    async def inspect_microscopy(key: str, body: dict) -> dict:
        from mechscape.io.microscopy import inspect_source

        srv.get_store(_unkey(key))
        source = str(body.get("path", "")).strip()
        if not source:
            raise HTTPException(400, "microscopy path is required")
        job = srv.new_job(key, "microscopy_inspect")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="inspecting microscopy metadata")
            try:
                loop = asyncio.get_running_loop()
                inspection = await loop.run_in_executor(None, lambda: inspect_source(source))
                job.metrics = {"inspection": inspection}
                job.status = "done"
            except Exception as exc:  # noqa: BLE001
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"microscopy inspection {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    @app.post("/projects/{key}/microscopy", dependencies=[Depends(auth)])
    async def add_microscopy(key: str, body: dict) -> dict:
        from mechscape.io.microscopy import add_linked_layer

        writable(key)
        store = srv.get_store(_unkey(key))
        job = srv.new_job(key, "microscopy_import")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="linking microscopy image")
            try:
                loop = asyncio.get_running_loop()
                layer = await loop.run_in_executor(None, lambda: add_linked_layer(store, body))
                if layer["format"] == "ome-tiff":
                    from mechscape.server.contracts import ModalityLayer, PluginDependency

                    document = document_for(store)
                    document.modality_layers = [item for item in document.modality_layers if item.id != layer["id"]]
                    document.modality_layers.append(ModalityLayer(
                        id=layer["id"], modality="multiplex_if", name=layer["name"],
                        element_keys=[], coordinate_system=f"microscopy_{layer['id']}_px",
                        unit="um" if layer.get("pixel_size_x_um") and layer.get("pixel_size_y_um") else "source pixels",
                        calibrated=bool(layer.get("pixel_size_x_um") and layer.get("pixel_size_y_um")),
                        source_reference=layer["source_path"],
                        plugin_id="org.mechscape.multiplexif", plugin_version="1.0.0",
                        metadata={"channels": layer["channels"], "width": layer["width"], "height": layer["height"]},
                    ))
                    if not any(item.id == "org.mechscape.multiplexif" and item.version == "1.0.0" for item in document.plugin_dependencies):
                        document.plugin_dependencies.append(PluginDependency(id="org.mechscape.multiplexif", version="1.0.0", sha256=""))
                    save_document(store, document)
                job.metrics = {"layer": layer, "layer_id": layer["id"]}
                job.status = "done"
            except Exception as exc:  # noqa: BLE001
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"microscopy import {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    @app.get(
        "/projects/{key}/microscopy/{layer_id}/tiles/{z}/{x}/{y}.png",
        dependencies=[Depends(auth)],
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
                srv.get_store(_unkey(key)), layer_id, z, x, y,
                channel, low, high, palette, gamma,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, IndexError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except (FileNotFoundError, RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/auto-registration",
        dependencies=[Depends(auth)],
    )
    async def auto_register_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.align.auto_registration import (
            PROVIDER_ID,
            ProviderUnavailable,
            RegistrationCancelled,
            get_provider,
        )
        from mechscape.io.microscopy import auto_registration_preflight

        writable(key)
        path = _unkey(key)
        store = srv.get_store(path)
        provider_id = str(body.get("provider_id", PROVIDER_ID))
        if str(body.get("target_kind", "tissue")) != "tissue":
            raise HTTPException(400, "Automatic registration currently supports the BF tissue target")
        try:
            provider = get_provider(provider_id)
            available, reason = provider.available()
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

        job = srv.new_job(key, "microscopy_auto_registration")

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
                loop = asyncio.get_running_loop()
                candidate = await loop.run_in_executor(
                    None,
                    lambda: provider.run(
                        store,
                        layer,
                        progress=report,
                        cancelled=lambda: job.cancel_requested,
                    ),
                )
                if job.cancel_requested:
                    job.status = "cancelled"
                else:
                    candidate["project_key"] = key
                    candidate["layer_id"] = layer_id
                    srv.registration_candidates[candidate["candidate_id"]] = candidate
                    # Candidates are small, but keep the in-memory preview cache bounded.
                    while len(srv.registration_candidates) > 32:
                        oldest = min(
                            srv.registration_candidates.values(),
                            key=lambda item: float(item.get("created_at", 0)),
                        )
                        srv.registration_candidates.pop(str(oldest["candidate_id"]), None)
                    job.metrics = {"candidate": candidate, "progress": 1.0, "phase": "done"}
                    job.status = "done"
            except RegistrationCancelled:
                job.status = "cancelled"
                job.error = None
            except Exception as exc:  # noqa: BLE001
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

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/auto-registration/apply",
        dependencies=[Depends(auth)],
    )
    def apply_auto_register_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import apply_auto_registration

        writable(key)
        candidate_id = str(body.get("candidate_id", "")).strip()
        if not candidate_id:
            raise HTTPException(400, "automatic registration candidate_id is required")
        candidate = srv.registration_candidates.get(candidate_id)
        if candidate is None:
            raise HTTPException(404, "automatic registration preview expired; run it again")
        if candidate.get("project_key") != key or candidate.get("layer_id") != layer_id:
            raise HTTPException(409, "automatic registration preview belongs to another layer")
        variant = str(body.get("variant", candidate.get("recommended_variant", "affine")))
        try:
            layer = apply_auto_registration(
                srv.get_store(_unkey(key)), layer_id, candidate, variant
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc
        srv.registration_candidates.pop(candidate_id, None)
        store = srv.get_store(_unkey(key))
        document = document_for(store)
        for item in document.modality_layers:
            if item.id == layer_id:
                item.transform_ids.append(f"{layer_id}:{layer.get('registration_revision', 0)}")
        save_document(store, document)
        return {"layer": layer, "selected_variant": variant}

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/registration",
        dependencies=[Depends(auth)],
    )
    def register_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import register_layer

        writable(key)
        try:
            store = srv.get_store(_unkey(key))
            result = register_layer(store, layer_id, body)
            from mechscape.io.microscopy import catalog_json

            revision = next(item["registration_revision"] for item in catalog_json(store)["layers"] if item["id"] == layer_id)
            document = document_for(store)
            for item in document.modality_layers:
                if item.id == layer_id:
                    item.transform_ids.append(f"{layer_id}:{revision}")
                    item.metadata["registration_pending"] = False
            save_document(store, document)
            return result
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/relink",
        dependencies=[Depends(auth)],
    )
    def relink_microscopy(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import relink_layer

        writable(key)
        path = str(body.get("path", "")).strip()
        if not path:
            raise HTTPException(400, "replacement microscopy path is required")
        try:
            return relink_layer(srv.get_store(_unkey(key)), layer_id, path)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/projects/{key}/microscopy/{layer_id}", dependencies=[Depends(auth)])
    def delete_microscopy(key: str, layer_id: str) -> dict:
        from mechscape.io.microscopy import remove_layer

        writable(key)
        try:
            store = srv.get_store(_unkey(key))
            remove_layer(store, layer_id)
            document = document_for(store)
            document.modality_layers = [item for item in document.modality_layers if item.id != layer_id]
            save_document(store, document)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"removed": layer_id}

    @app.post(
        "/projects/{key}/microscopy/{layer_id}/features",
        dependencies=[Depends(auth)],
    )
    def microscopy_features_unavailable(key: str, layer_id: str, body: dict) -> dict:
        from mechscape.io.microscopy import catalog_json

        catalog = catalog_json(srv.get_store(_unkey(key)))
        if not any(layer["id"] == layer_id for layer in catalog["layers"]):
            raise HTTPException(404, f"No microscopy layer named {layer_id!r}")
        raise HTTPException(
            501,
            "Microscopy niche measurement is not available in this recovery build; linked display and registration are available.",
        )

    @app.get("/projects/{key}/qi-rois", dependencies=[Depends(auth)])
    def qi_rois(key: str, cs: str = "stage_um") -> dict:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        try:
            return qi_rois_json(srv.get_store(_unkey(key)), cs)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/qi-rois/range", dependencies=[Depends(auth)])
    def qi_roi_range(key: str, channel: str, low: float = 2.0, high: float = 98.0, log: bool = False) -> dict:
        """Shared contrast limits for displaying every QI map of one channel."""
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "QI contrast percentiles must satisfy 0 <= low < high <= 100")
        try:
            return qi_channel_range(srv.get_store(_unkey(key)), channel, low=low, high=high, log=log)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/qi-rois/{roi_id}/image", dependencies=[Depends(auth)])
    def qi_roi_image(
        key: str,
        roi_id: str,
        channel: str,
        low: float = 2.0,
        high: float = 98.0,
        palette: str = "viridis",
        cs: str = "stage_um",
        vmin: Optional[float] = None,
        vmax: Optional[float] = None,
        log: bool = False,
    ) -> Response:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "QI contrast percentiles must satisfy 0 <= low < high <= 100")
        if (vmin is None) != (vmax is None) or (vmin is not None and not vmin < vmax):
            raise HTTPException(400, "vmin and vmax must be given together with vmin < vmax")
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported QI palette")
        try:
            png, meta = qi_image_png(
                srv.get_store(_unkey(key)), roi_id, channel,
                low=low, high=high, palette=palette, coord_system=cs,
                vmin=vmin, vmax=vmax, log=log,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(
            png,
            media_type="image/png",
            headers={
                "X-QI-Meta": json.dumps(meta),
                "Access-Control-Expose-Headers": "X-QI-Meta",
            },
        )

    # ---- general multi-method AFM scan collections ------------------ #
    @app.get("/projects/{key}/scan-collections", dependencies=[Depends(auth)])
    def scan_collections(key: str, cs: str = "stage_um") -> dict:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        try:
            return scan_catalog_json(srv.get_store(_unkey(key)), cs)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/scans", dependencies=[Depends(auth)])
    def scans(key: str, collection_id: str = "", bbox: str = "", cs: str = "stage_um") -> dict:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        parsed_bbox = None
        if bbox:
            try:
                parsed_bbox = tuple(float(item) for item in bbox.split(","))
                if len(parsed_bbox) != 4:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "bbox must be x0,y0,x1,y1") from exc
        try:
            return scans_json(
                srv.get_store(_unkey(key)), collection_id=collection_id,
                bbox=parsed_bbox, coord_system=cs,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/scans/{scan_id}/image", dependencies=[Depends(auth)])
    def scan_image(
        key: str,
        scan_id: str,
        quantity: str,
        frequency_hz: Optional[float] = None,
        low: float = 2.0,
        high: float = 98.0,
        palette: str = "viridis",
        cs: str = "stage_um",
    ) -> Response:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        if not quantity.strip():
            raise HTTPException(400, "quantity is required")
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "contrast percentiles must satisfy 0 <= low < high <= 100")
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported scan palette")
        try:
            png, meta = scan_image_png(
                srv.get_store(_unkey(key)), scan_id, quantity,
                frequency_hz=frequency_hz, low=low, high=high,
                palette=palette, coord_system=cs,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(
            png, media_type="image/png",
            headers={
                "X-Scan-Meta": json.dumps(meta),
                "Access-Control-Expose-Headers": "X-Scan-Meta",
            },
        )

    # ---- Explore spatial interpolation plugins --------------------- #
    @app.get("/explore/interpolation/providers", dependencies=[Depends(auth)])
    def interpolation_providers() -> dict:
        from mechscape.explore.interpolation import provider_catalog

        return {"providers": provider_catalog()}

    @app.get("/projects/{key}/interpolations", dependencies=[Depends(auth)])
    def interpolations(key: str, cs: str = "stage_um") -> dict:
        from mechscape.explore.interpolation import interpolation_catalog_json

        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        return interpolation_catalog_json(srv.get_store(_unkey(key)), cs)

    @app.post("/projects/{key}/interpolations", dependencies=[Depends(auth)])
    async def create_interpolation(key: str, body: dict) -> dict:
        from mechscape.explore.interpolation import (
            INTERPOLATION_PROVIDER_ID,
            get_provider,
            run_interpolation,
        )

        writable(key)
        path = _unkey(key)
        store = srv.get_store(path)
        provider_id = str(body.get("provider_id") or INTERPOLATION_PROVIDER_ID)
        try:
            provider = get_provider(provider_id)
            available, reason = provider.available()
            if not available:
                raise ValueError(reason or f"Provider {provider_id!r} is unavailable")
            collection_id = str(body.get("collection_id", "")).strip()
            quantity = str(body.get("quantity", "")).strip()
            if not collection_id:
                raise ValueError("Choose one scan collection to interpolate")
            if not any(
                str(item.get("id")) == collection_id
                for item in store.manifest.get("scan_catalog", {}).get("collections", [])
            ):
                raise LookupError(f"No scan collection named {collection_id!r}")
            if (
                "mech" not in store.sdata.tables
                or quantity not in parameter_table(store).var_names
            ):
                raise ValueError(f"Channel {quantity!r} is unavailable")
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

        job = srv.new_job(key, "spatial_interpolation")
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
                    phase=phase,
                    progress=max(0.0, min(1.0, float(fraction))),
                    message=message,
                )
                job.emit(message=message, metrics=job.metrics)

            try:
                loop = asyncio.get_running_loop()
                layer = await loop.run_in_executor(
                    None,
                    lambda: run_interpolation(
                        store,
                        body,
                        progress=progress,
                        cancelled=lambda: job.cancel_requested,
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
                    srv.reload(path)
            except InterruptedError:
                job.status = "cancelled"
                job.metrics.update(message="Spatial interpolation cancelled")
            except Exception as exc:  # noqa: BLE001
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

    @app.get(
        "/projects/{key}/interpolations/{layer_id}/image",
        dependencies=[Depends(auth)],
    )
    def interpolation_image(
        key: str,
        layer_id: str,
        low: float = 2.0,
        high: float = 98.0,
        palette: str = "viridis",
        cs: str = "stage_um",
    ) -> Response:
        from mechscape.explore.interpolation import interpolation_image_png

        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        if not 0 <= low < high <= 100:
            raise HTTPException(
                400, "contrast percentiles must satisfy 0 <= low < high <= 100"
            )
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported interpolation palette")
        try:
            png, meta = interpolation_image_png(
                srv.get_store(_unkey(key)),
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

    @app.delete(
        "/projects/{key}/interpolations/{layer_id}",
        dependencies=[Depends(auth)],
    )
    def delete_interpolation(key: str, layer_id: str) -> dict:
        from mechscape.explore.interpolation import remove_interpolation

        writable(key)
        try:
            remove_interpolation(srv.get_store(_unkey(key)), layer_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        srv.reload(_unkey(key))
        return {"removed": layer_id}

    @app.get("/projects/{key}/observations", dependencies=[Depends(auth)])
    def observations(
        key: str,
        offset: int = 0,
        limit: int = 5000,
        bbox: str = "",
        channels: str = "",
        collection_id: str = "",
        frequency_hz: Optional[float] = None,
        format: str = "json",
        include_excluded: bool = False,
    ) -> Any:
        """Return a page of niche observations, optionally clipped to x0,y0,x1,y1."""
        import numpy as np

        store = srv.get_store(_unkey(key))
        if "mech" not in store.sdata.tables:
            return {"offset": 0, "limit": limit, "total": 0, "rows": [], "channels": []}
        adata = parameter_table(store)
        available = list(map(str, adata.var_names))
        requested = [item for item in channels.split(",") if item] or available
        unknown = [item for item in requested if item not in available]
        if unknown:
            raise HTTPException(400, f"unknown channels: {', '.join(unknown)}")
        if offset < 0 or not 1 <= limit <= 100_000:
            raise HTTPException(400, "offset must be non-negative and limit must be 1..100000")
        coords = np.asarray(adata.obsm["spatial"], dtype=float)
        mask = np.ones(adata.n_obs, dtype=bool)
        if not include_excluded:
            from mechscape.io.workspace import excluded_niche_ids
            mask &= ~adata.obs["niche_id"].astype(str).isin(excluded_niche_ids(store.path)).to_numpy()
        if collection_id:
            if "collection_id" not in adata.obs:
                raise HTTPException(400, "collection filtering is unavailable for this legacy project")
            mask &= adata.obs["collection_id"].astype(str).to_numpy() == collection_id
        if bbox:
            try:
                x0, y0, x1, y1 = [float(item) for item in bbox.split(",")]
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "bbox must be x0,y0,x1,y1") from exc
            mask &= ((coords[:, 0] >= min(x0, x1)) & (coords[:, 0] <= max(x0, x1))
                     & (coords[:, 1] >= min(y0, y1)) & (coords[:, 1] <= max(y0, y1)))
        matched = np.flatnonzero(mask)
        page = matched[offset:offset + limit]
        try:
            matrix = observation_matrix(adata, requested, frequency_hz)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        records = []
        for row_index in page:
            obs = adata.obs.iloc[int(row_index)]
            record: dict[str, Any] = {
                "niche_id": str(obs.get("niche_id", row_index)),
                "label": str(obs.get("label", "unknown")),
                "x": float(coords[row_index, 0]),
                "y": float(coords[row_index, 1]),
                "collection_id": str(obs.get("collection_id", "")),
                "acquisition_id": str(obs.get("acquisition_id", "")),
                "method": str(obs.get("method", "")),
                "sampling_x_um": float(obs.get("sampling_x_um", 0.0)),
                "sampling_y_um": float(obs.get("sampling_y_um", 0.0)),
            }
            for column_index, channel in enumerate(requested):
                value = matrix[row_index, column_index]
                record[channel] = float(value) if np.isfinite(value) else None
            records.append(record)
        if format == "arrow":
            try:
                import pyarrow as pa
            except ImportError as exc:
                raise HTTPException(501, "Arrow export requires the server extra") from exc
            sink = pa.BufferOutputStream()
            table = pa.Table.from_pylist(records)
            with pa.ipc.new_stream(sink, table.schema) as writer:
                writer.write_table(table)
            return Response(sink.getvalue().to_pybytes(), media_type="application/vnd.apache.arrow.stream")
        if format != "json":
            raise HTTPException(400, "format must be json or arrow")
        return {"offset": offset, "limit": limit, "total": int(len(matched)),
                "rows": records, "channels": requested, "frequency_hz": frequency_hz}

    @app.put("/projects/{key}/sites/positions", dependencies=[Depends(auth)])
    def put_site_positions(key: str, body: dict) -> dict:
        """Persist manually placed niche centres (stage µm), with provenance."""
        writable(key)
        positions = body.get("positions")
        if not isinstance(positions, list):
            raise HTTPException(400, "positions must be a list of {niche_id, x, y}")
        try:
            return update_site_positions(
                srv.get_store(_unkey(key)), positions, reason=str(body.get("reason", "")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/projects/{key}/sites/positions/reset", dependencies=[Depends(auth)])
    def reset_positions(key: str, body: Optional[dict] = None) -> dict:
        """Restore acquisition coordinates for the given niches (all when omitted)."""
        writable(key)
        niche_ids = (body or {}).get("niche_ids") or None
        try:
            return reset_site_positions(srv.get_store(_unkey(key)), niche_ids)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/sites/deleted", dependencies=[Depends(auth)])
    def list_deleted_sites(key: str) -> dict:
        """Archived (deleted) niches that can still be restored."""
        return deleted_sites_json(srv.get_store(_unkey(key)))

    @app.post("/projects/{key}/sites/delete", dependencies=[Depends(auth)])
    def delete_niches(key: str, body: dict) -> dict:
        """Remove niches from the measurement table into a restorable archive."""
        writable(key)
        niche_ids = body.get("niche_ids")
        if not isinstance(niche_ids, list) or not niche_ids:
            raise HTTPException(400, "niche_ids must be a non-empty list")
        try:
            return delete_sites(srv.get_store(_unkey(key)), niche_ids, reason=str(body.get("reason", "")))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/projects/{key}/sites/restore", dependencies=[Depends(auth)])
    def restore_niches(key: str, body: Optional[dict] = None) -> dict:
        """Restore archived niches (all of them when niche_ids is empty)."""
        writable(key)
        try:
            return restore_deleted_sites(srv.get_store(_unkey(key)), (body or {}).get("niche_ids") or None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/sites/{site_id}", dependencies=[Depends(auth)])
    def site_detail(key: str, site_id: str, frequency_hz: Optional[float] = None) -> dict:
        import numpy as np

        store = srv.get_store(_unkey(key))
        adata = parameter_table(store)
        ids = adata.obs["niche_id"].astype(str).to_numpy()
        matches = np.flatnonzero(ids == str(site_id))
        if not len(matches):
            raise HTTPException(404, f"no measurement site {site_id!r}")
        index = int(matches[0])
        coords = np.asarray(adata.obsm["spatial"], dtype=float)
        try:
            values = observation_matrix(adata, list(map(str, adata.var_names)), frequency_hz)[index]
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        obs = adata.obs.iloc[index]

        def clean(value: Any) -> Any:
            if value is None:
                return None
            if isinstance(value, (np.bool_, bool)):
                return bool(value)
            if isinstance(value, (np.integer, int)):
                return int(value)
            if isinstance(value, (np.floating, float)):
                return float(value) if np.isfinite(value) else None
            return str(value)

        distances = np.sum((coords - coords[index]) ** 2, axis=1)
        if "collection_id" in adata.obs:
            same_collection = (
                adata.obs["collection_id"].astype(str).to_numpy()
                == str(obs.get("collection_id", ""))
            )
            distances[~same_collection] = np.inf
        neighbors = np.argsort(distances)[1:7]
        return {
            "niche_id": str(site_id),
            "coordinates": {"x": float(coords[index, 0]), "y": float(coords[index, 1]),
                            "coordinate_system": "stage_um"},
            "original_coordinates": (
                {"x": float(adata.obsm["spatial_original"][index][0]),
                 "y": float(adata.obsm["spatial_original"][index][1]),
                 "coordinate_system": "stage_um"}
                if "spatial_original" in adata.obsm
                and not np.allclose(adata.obsm["spatial_original"][index], coords[index])
                else None
            ),
            "metadata": {str(name): clean(value) for name, value in obs.items()
                         if str(name) not in ("region", "instance_id")},
            "values": {str(name): clean(value) for name, value in zip(adata.var_names, values)},
            "frequency_hz": frequency_hz,
            "neighbors": [{"niche_id": str(ids[item]), "distance_um": float(np.sqrt(distances[item]))}
                          for item in neighbors],
        }

    @app.get("/projects/{key}/groups", dependencies=[Depends(auth)])
    def list_groups(key: str) -> list[dict]:
        store = srv.get_store(_unkey(key))
        return [group.model_dump() for group in document_for(store).groups]

    @app.post("/projects/{key}/groups", dependencies=[Depends(auth)])
    def create_group(key: str, body: dict) -> dict:
        from mechscape.server.contracts import SelectionGroup

        writable(key)
        store = srv.get_store(_unkey(key))
        group = SelectionGroup.model_validate(body)
        with project_lock(store):
            document = document_for(store)
            document.groups.append(group)
            save_document(store, document)
        return group.model_dump()

    @app.put("/projects/{key}/groups/{group_id}", dependencies=[Depends(auth)])
    def update_group(key: str, group_id: str, body: dict) -> dict:
        from mechscape.server.contracts import SelectionGroup, utc_now

        writable(key)
        store = srv.get_store(_unkey(key))
        with project_lock(store):
            document = document_for(store)
            index = next((i for i, item in enumerate(document.groups) if item.id == group_id), None)
            if index is None:
                raise HTTPException(404, "no such selection group")
            payload = document.groups[index].model_dump()
            payload.update(body)
            payload.update(id=group_id, updated_at=utc_now())
            document.groups[index] = SelectionGroup.model_validate(payload)
            save_document(store, document)
            return document.groups[index].model_dump()

    @app.delete("/projects/{key}/groups/{group_id}", dependencies=[Depends(auth)])
    def delete_group(key: str, group_id: str) -> dict:
        writable(key)
        store = srv.get_store(_unkey(key))
        with project_lock(store):
            document = document_for(store)
            original = len(document.groups)
            document.groups = [item for item in document.groups if item.id != group_id]
            if len(document.groups) == original:
                raise HTTPException(404, "no such selection group")
            save_document(store, document)
        return {"deleted": group_id}

    @app.get("/projects/{key}/annotations", dependencies=[Depends(auth)])
    def get_annotations(key: str) -> dict:
        document = document_for(srv.get_store(_unkey(key)))
        return {"revision": document.annotation_revision,
                "annotations": [item.model_dump() for item in document.annotations]}

    @app.put("/projects/{key}/annotations", dependencies=[Depends(auth)])
    def save_annotations(key: str, body: dict) -> dict:
        from mechscape.server.contracts import AnnotationDocument
        writable(key)
        try:
            request = AnnotationDocument.model_validate(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        store = srv.get_store(_unkey(key))
        with project_lock(store):
            document = document_for(store)
            if request.revision != document.annotation_revision:
                raise HTTPException(409, "Annotations changed in another view. Reload annotations before editing.")
            document.annotations = request.annotations
            document.annotation_revision += 1
            save_document(store, document)
            return {"revision": document.annotation_revision,
                    "annotations": [item.model_dump() for item in document.annotations]}

    @app.get("/projects/{key}/workspace", dependencies=[Depends(auth)])
    def get_workspace(key: str) -> dict:
        store = srv.get_store(_unkey(key))
        return document_for(store).model_dump()

    @app.put("/projects/{key}/workspace/view", dependencies=[Depends(auth)])
    def save_view_state(key: str, body: dict) -> dict:
        writable(key)
        store = srv.get_store(_unkey(key))
        with project_lock(store):
            document = document_for(store)
            document.view_state = body
            save_document(store, document)
        return document.view_state

    @app.get("/projects/{key}/curves/{site_id}", dependencies=[Depends(auth)])
    def curves(key: str, site_id: str, curve_index: Optional[int] = None, include_preprocessing: bool = True) -> dict:
        from mechscape.io.curves import curve_bundle

        try:
            return curve_bundle(srv.get_store(_unkey(key)), site_id, curve_index, include_preprocessing=include_preprocessing).model_dump()
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{key}/fits", dependencies=[Depends(auth)])
    def list_fits(key: str, site_id: str = "") -> list[dict]:
        store = srv.get_store(_unkey(key))
        fits = document_for(store).fits
        if site_id:
            fits = [item for item in fits if item.site_id == site_id]
        return [item.model_dump() for item in fits]

    @app.post("/projects/{key}/fits", dependencies=[Depends(auth)])
    async def create_fit(key: str, body: dict) -> dict:
        from mechscape.server.contracts import FitRequest, FitRun

        writable(key)
        path = _unkey(key)
        store = srv.get_store(path)
        try:
            request = FitRequest.model_validate(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        run = FitRun(site_id=request.site_id, curve_index=request.curve_index,
                     status="queued", config=request.model_dump())
        document = document_for(store)
        document.fits.append(run)
        save_document(store, document)
        job = srv.new_job(key, "refit")

        async def _work() -> None:
            from mechscape.io.curves import refit_site

            job.status = "running"
            job.emit(message=f"re-fitting niche {request.site_id}")
            try:
                loop = asyncio.get_running_loop()
                fitted = await loop.run_in_executor(None, lambda: refit_site(store, request))
                fitted.id = run.id
                fitted.created_at = run.created_at
                fitted.status = "cancelled" if job.cancel_requested else "done"
                latest = document_for(store)
                latest.fits = [fitted if item.id == run.id else item for item in latest.fits]
                save_document(store, latest)
                job.metrics = {"fit_id": run.id, "site_id": request.site_id,
                               "fit": fitted.model_dump()}
                job.status = fitted.status
            except Exception as exc:  # noqa: BLE001
                import traceback

                latest = document_for(store)
                for item in latest.fits:
                    if item.id == run.id:
                        item.status = "failed"
                        item.error = f"{type(exc).__name__}: {exc}"
                save_document(store, latest)
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"refit {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id, "fit_id": run.id}

    @app.post("/projects/{key}/fits/{fit_id}/activate", dependencies=[Depends(auth)])
    def activate_fit(key: str, fit_id: str) -> dict:
        writable(key)
        store = srv.get_store(_unkey(key))
        document = document_for(store)
        selected = next((item for item in document.fits if item.id == fit_id), None)
        if selected is None:
            raise HTTPException(404, "no such fit run")
        if selected.status != "done":
            raise HTTPException(409, "only a completed fit can be activated")
        for item in document.fits:
            if item.site_id == selected.site_id:
                item.active = item.id == fit_id
        save_document(store, document)
        return selected.model_dump()

    @app.get("/projects/{key}/analyses", dependencies=[Depends(auth)])
    def list_analyses(key: str) -> list[dict]:
        store = srv.get_store(_unkey(key))
        return [item.model_dump() for item in document_for(store).analyses]

    @app.post("/projects/{key}/analyses", dependencies=[Depends(auth)])
    async def create_analysis(key: str, body: dict) -> dict:
        from mechscape.server.contracts import AnalysisRequest, AnalysisRun
        from mechscape.analysis.inputs import prepare_inputs, save_input_snapshot

        writable(key)
        path = _unkey(key)
        store = srv.get_store(path)
        try:
            request = AnalysisRequest.model_validate(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if request.kind not in {"group_compare", "correlation", "pca", "cluster", "moran", "variogram"}:
            raise HTTPException(409, "this analysis requires an OS-sandboxed plugin worker")
        document = document_for(store)
        try:
            input_table, frozen_request, frozen_groups, input_snapshot = prepare_inputs(store, request, document.groups)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        run = AnalysisRun(
            kind=request.kind,
            name=request.name.strip() or request.kind.replace("_", " ").title(),
            status="queued",
            channels=frozen_request.channels,
            group_ids=request.group_ids,
            params=request.params,
            seed=request.seed,
            input_snapshot=input_snapshot,
        )
        try:
            run.input_snapshot["values_path"] = save_input_snapshot(store, run.id, input_table, input_snapshot)
        except (OSError, ValueError) as exc:
            raise HTTPException(400, f"Cannot retain analysis inputs: {exc}") from exc
        document.analyses.append(run)
        save_document(store, document)
        job = srv.new_job(key, f"analysis:{request.kind}")

        async def _work() -> None:
            from mechscape.analysis.guided import run_guided_analysis

            job.status = "running"
            job.emit(message=f"{run.name} started")
            try:
                loop = asyncio.get_running_loop()
                result = await loop.run_in_executor(
                    None,
                    lambda: run_guided_analysis(input_table, frozen_request, frozen_groups),
                )
                latest = document_for(store)
                for item in latest.analyses:
                    if item.id == run.id:
                        item.status = "cancelled" if job.cancel_requested else "done"
                        item.result = {} if job.cancel_requested else result
                save_document(store, latest)
                job.status = "cancelled" if job.cancel_requested else "done"
                job.metrics = {"analysis_id": run.id, "result": result}
            except Exception as exc:  # noqa: BLE001
                import traceback

                latest = document_for(store)
                for item in latest.analyses:
                    if item.id == run.id:
                        item.status = "failed"
                        item.error = f"{type(exc).__name__}: {exc}"
                save_document(store, latest)
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"{run.name} {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id, "analysis_id": run.id}

    @app.get("/projects/{key}/cohorts", dependencies=[Depends(auth)])
    def list_cohorts(key: str) -> list[dict]:
        store = srv.get_store(_unkey(key))
        return [item.model_dump() for item in document_for(store).cohorts]

    def validate_cohort_sources(cohort):
        available = None
        included_samples = set()
        included_paths = set()
        for sample in cohort.samples:
            try:
                sample_store = srv.open_store(sample.project_path)
            except (FileNotFoundError, ValueError, OSError) as exc:
                raise HTTPException(400, f"cannot open cohort sample {sample.project_path}: {exc}") from exc
            binding = document_for(sample_store).sample_binding
            if binding:
                sample.sample_uid = binding.sample.id
                sample.acquisition_id = binding.acquisition_id
                sample.specimen_id = binding.sample.specimen_id
                sample.section_id = binding.sample.section_id
                sample.tissue = binding.sample.tissue
                sample.study_id = binding.sample.study_id
            else:
                sample.sample_uid = ""
                sample.acquisition_id = ""
            if not sample.included:
                continue
            canonical = str(sample_store.path.resolve())
            if canonical in included_paths or (sample.sample_uid and sample.sample_uid in included_samples):
                raise HTTPException(409, "A biological sample cannot appear twice as independent cohort samples. Choose one acquisition per sample.")
            included_paths.add(canonical)
            if sample.sample_uid:
                included_samples.add(sample.sample_uid)
            channels = set(map(str, parameter_table(sample_store).var_names))
            available = channels if available is None else available & channels
        if not available:
            raise HTTPException(409, "included cohort samples do not share a mechanomics channel")
        return available

    @app.post("/projects/{key}/cohorts", dependencies=[Depends(auth)])
    def create_cohort(key: str, body: dict) -> dict:
        from mechscape.server.contracts import CohortManifest

        writable(key)
        store = srv.get_store(_unkey(key))
        try:
            cohort = CohortManifest.model_validate(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not cohort.samples:
            raise HTTPException(400, "a cohort needs at least one sample")
        available = validate_cohort_sources(cohort)
        document = document_for(store)
        document.cohorts.append(cohort)
        save_document(store, document)
        payload = cohort.model_dump()
        payload["shared_channels"] = sorted(available)
        return payload

    @app.put("/projects/{key}/cohorts/{cohort_id}", dependencies=[Depends(auth)])
    def update_cohort(key: str, cohort_id: str, body: dict) -> dict:
        from mechscape.server.contracts import CohortManifest, utc_now

        writable(key)
        store = srv.get_store(_unkey(key))
        document = document_for(store)
        index = next((i for i, item in enumerate(document.cohorts) if item.id == cohort_id), None)
        if index is None:
            raise HTTPException(404, "no such cohort")
        payload = document.cohorts[index].model_dump()
        payload.update(body)
        payload.update(id=cohort_id, updated_at=utc_now())
        try:
            updated = CohortManifest.model_validate(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        validate_cohort_sources(updated)
        document.cohorts[index] = updated
        save_document(store, document)
        return document.cohorts[index].model_dump()

    @app.get("/projects/{key}/cohorts/{cohort_id}/summary", dependencies=[Depends(auth)])
    def cohort_summary(key: str, cohort_id: str) -> dict:
        import numpy as np

        store = srv.get_store(_unkey(key))
        cohort = next((item for item in document_for(store).cohorts if item.id == cohort_id), None)
        if cohort is None:
            raise HTTPException(404, "no such cohort")
        opened = []
        shared: set[str] | None = None
        for sample in cohort.samples:
            if not sample.included:
                continue
            sample_store = srv.open_store(sample.project_path)
            adata = parameter_table(sample_store)
            from mechscape.io.workspace import excluded_niche_ids
            keep = ~adata.obs["niche_id"].astype(str).isin(excluded_niche_ids(sample_store.path))
            adata = adata[keep].copy()
            channels = set(map(str, adata.var_names))
            shared = channels if shared is None else shared & channels
            opened.append((sample, sample_store, adata))
        shared_names = sorted(shared or [])
        samples = []
        for sample, sample_store, adata in opened:
            matrix = np.asarray(adata[:, shared_names].X, dtype=float) if shared_names else np.empty((adata.n_obs, 0))
            samples.append({
                "sample_id": sample.sample_id,
                "condition": sample.condition,
                "batch": sample.batch,
                "project_key": _key(sample_store.path),
                "n_sites": int(adata.n_obs),
                "medians": {name: (float(value) if np.isfinite(value) else None)
                            for name, value in zip(shared_names, np.nanmedian(matrix, axis=0) if adata.n_obs else np.full(len(shared_names), np.nan))},
                "missing_fraction": {name: float(np.mean(~np.isfinite(matrix[:, index]))) if adata.n_obs else None
                                     for index, name in enumerate(shared_names)},
            })
        return {"cohort": cohort.model_dump(), "shared_channels": shared_names, "samples": samples}

    @app.get("/projects/{key}/export/table", dependencies=[Depends(auth)])
    def export_table(key: str, format: str = "csv", group_id: str = "", include_excluded: bool = False) -> Response:
        import io
        import numpy as np
        import pandas as pd

        store = srv.get_store(_unkey(key))
        adata = parameter_table(store)
        frame = pd.DataFrame(np.asarray(adata.X, dtype=float), columns=list(adata.var_names))
        frame.insert(0, "niche_id", adata.obs["niche_id"].astype(str).to_numpy())
        coords = np.asarray(adata.obsm["spatial"], dtype=float)
        frame.insert(1, "x_um", coords[:, 0])
        frame.insert(2, "y_um", coords[:, 1])
        metadata_columns = [
            "collection_id", "collection_label", "acquisition_id", "method",
            "source_label", "timestamp", "pixel_row", "pixel_column", "curve_index",
            "sampling_x_um", "sampling_y_um", "scan_angle_rad", "reflected",
            "positioned", "processed", "source_file", "source_tsv",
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
            group = next((item for item in document_for(store).groups if item.id == group_id), None)
            if group is None:
                raise HTTPException(404, "no such selection group")
            frame = frame[frame["niche_id"].isin(group.niche_ids)]
        if format == "csv":
            return Response(frame.to_csv(index=False), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{store.sample_id}.csv"'})
        if format == "parquet":
            buffer = io.BytesIO()
            try:
                frame.to_parquet(buffer, index=False)
            except ImportError as exc:
                raise HTTPException(501, "Parquet export requires pyarrow") from exc
            return Response(buffer.getvalue(), media_type="application/vnd.apache.parquet",
                            headers={"Content-Disposition": f'attachment; filename="{store.sample_id}.parquet"'})
        raise HTTPException(400, "format must be csv or parquet")

    @app.post("/projects/{key}/snapshots", dependencies=[Depends(auth)])
    async def export_snapshot(key: str, body: dict) -> dict:
        from mechscape.io.snapshot import create_snapshot

        store = srv.get_store(_unkey(key))
        output = str(body.get("output", "")).strip()
        if not output:
            raise HTTPException(400, "output path is required")
        compact = bool(body.get("compact", False))
        job = srv.new_job(key, "snapshot")

        async def _work() -> None:
            job.status = "running"
            job.emit(message="creating portable snapshot")
            try:
                loop = asyncio.get_running_loop()
                path = await loop.run_in_executor(
                    None, lambda: create_snapshot(store, output, compact=compact)
                )
                job.status = "cancelled" if job.cancel_requested else "done"
                job.metrics = {"path": str(path), "compact": compact}
            except Exception as exc:  # noqa: BLE001
                import traceback

                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            finally:
                import time as _t

                job.finished = _t.time()
                job.emit(message=f"snapshot {job.status}", metrics=job.metrics, error=job.error)

        asyncio.create_task(_work())
        return {"job_id": job.id}

    @app.post("/projects/{key}/register", dependencies=[Depends(auth)])
    def do_register(key: str, body: dict) -> dict:
        writable(key)
        path = _unkey(key)
        store = srv.get_store(path)
        cfg = RegisterConfig(
            method=body.get("method", "landmark_affine"),
            image_landmarks_px=[tuple(p) for p in body.get("image_px", [])],
            site_landmarks_um=[tuple(p) for p in body.get("site_um", [])],
            translate_um=tuple(body.get("translate_um", (0.0, 0.0))),
            rotation_deg=body.get("rotation_deg", 0.0),
            tps_smoothing=body.get("tps_smoothing", 1.0),
        )
        from mechscape.align.register import register as _register

        try:
            metrics = _register(store, cfg, force=True)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        srv.reload(path)
        return metrics

    @app.get("/projects/{key}/qc/{stage}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def qc(key: str, stage: str) -> Any:
        store = srv.get_store(_unkey(key))
        html = store.qc_dir / f"{stage}.html"
        if not html.exists():
            raise HTTPException(404, f"no QC report for {stage!r}")
        return HTMLResponse(html.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ #
    def _project_summary(store) -> dict:
        import numpy as np

        from mechscape.io.microscopy import catalog_json
        from mechscape.io.project_root import project_root_for_store

        sd = store.sdata
        document = document_for(store)
        channel_meta: dict[str, dict[str, Any]] = {}
        n_sites_with_values = 0
        if "mech" in sd.tables:
            table = parameter_table(store)
            if "has_values" in table.obs:
                n_sites_with_values = int(table.obs["has_values"].astype(bool).sum())
            elif table.n_vars:
                n_sites_with_values = int(
                    np.isfinite(np.asarray(table.X, dtype=float)).any(axis=1).sum()
                )
            for channel in map(str, table.var_names):
                meta: dict[str, Any] = {}
                for column in ("quantity", "unit", "source", "description"):
                    if column in table.var.columns:
                        value = table.var.loc[channel, column]
                        if value is not None and str(value) not in ("", "nan"):
                            meta[column] = str(value)
                channel_meta[channel] = meta
        microscopy = catalog_json(store)
        interpolation_layers = list(
            store.manifest.get("interpolation_catalog", {}).get("layers", [])
        )
        scan_catalog = feature_catalog(store, store.manifest.get("scan_catalog", {}))
        scan_collections = list(scan_catalog.get("collections", []))
        scan_acquisitions = list(scan_catalog.get("acquisitions", []))
        mechanical_channels = list(table.var_names) if "mech" in sd.tables else []
        microscopy_feature_channels = [
            str(channel)
            for name, table in sd.tables.items()
            if str(name).startswith("microscopy_features_")
            for channel in table.var_names
        ]
        return {
            "key": _key(store.path),
            "path": str(store.path),
            "project_root": str(project_root_for_store(store.path) or ""),
            "sample_id": store.sample_id,
            "sample_binding": document.sample_binding.model_dump(mode="json") if document.sample_binding else None,
            "read_only": str(store.path.resolve()) in srv.read_only_paths,
            "images": list(sd.images),
            "tables": list(sd.tables),
            "shapes": list(sd.shapes),
            "n_sites": int(sd.tables["mech"].n_obs) if "mech" in sd.tables else 0,
            "n_sites_with_values": n_sites_with_values,
            "channels": mechanical_channels + microscopy_feature_channels,
            "mechanical_channels": mechanical_channels,
            "parameter_set": table.uns.get("mechanical_feature_set") if "mech" in sd.tables else None,
            "microscopy_feature_channels": microscopy_feature_channels,
            "channel_meta": channel_meta,
            "channel_specs": scan_catalog.get("channel_specs", []),
            "frequencies_hz": scan_catalog.get("frequencies_hz", []),
            "scan_collections": scan_collections,
            "n_scan_collections": len(scan_collections),
            "n_scan_acquisitions": len(scan_acquisitions),
            "microscopy_layers": microscopy["layers"],
            "n_microscopy_layers": len(microscopy["layers"]),
            "interpolation_layers": interpolation_layers,
            "n_interpolation_layers": len(interpolation_layers),
            "n_qi_rois": len(store.manifest.get("qi_catalog", {}).get("rois", [])),
            "n_qi_positioned": sum(
                bool(roi.get("positioned"))
                for roi in store.manifest.get("qi_catalog", {}).get("rois", [])
            ),
            "qi_channels": list(store.manifest.get("qi_catalog", {}).get("channel_meta", {})),
            "group_count": len(document.groups),
            "fit_count": len(document.fits),
            "analysis_count": len(document.analyses),
            "cohort_count": len(document.cohorts),
            "stages": {
                op: {"runs": len(runs), "latest": runs[-1].get("metrics", {})}
                for op, runs in store.provenance().items()
            },
            "registered": "registration" in store.manifest,
            "registration": store.manifest.get("registration"),
            "last_run": store.manifest.get("last_run"),
        }

    web_root = Path(static_dir).resolve() if static_dir else None
    if web_root and (web_root / "index.html").exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/app", StaticFiles(directory=web_root, html=True), name="desktop-app")

    from mechscape.server.preprocessing import register_preprocessing_routes
    register_preprocessing_routes(app, srv, auth, writable, _unkey)
    from mechscape.server.features import register_feature_routes
    register_feature_routes(app, srv, auth, writable, _unkey, document_for)
    from mechscape.server.force_qc import register_qc_routes
    register_qc_routes(app, srv, auth, writable, _unkey, document_for, save_document)
    from mechscape.server.samples import register_sample_routes
    register_sample_routes(app, auth)
    return app


def run_server(port: int = 8760, token: Optional[str] = None, host: str = "127.0.0.1") -> None:
    import uvicorn

    _start_parent_watchdog()
    app = create_app(token=token, static_dir=os.environ.get("MECHSCAPE_WEB_DIST"))
    print(f"\n  mechscape-server  http://{host}:{port}")
    print(f"  token: {app.state.token}\n")
    uvicorn.run(app, host=host, port=port, log_level="info")
