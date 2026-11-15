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
from mechscape.application.processing.features import parameter_table, feature_catalog, project_lock
from mechscape.models.config import (
    BuildLayerConfig,
    ImportQiConfig,
    ImportScansConfig,
    RegisterConfig,
    TiltMergeConfig,
)
from mechscape.application.legacy_state import (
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
        from mechscape.application.processing.tilt_merge import tilt_merge

        return tilt_merge
    if name == "build_layer":
        from mechscape.application.processing.build_layer import build_layer

        return build_layer
    if name == "import_scans":
        from mechscape.application.processing.import_scans import import_scans

        return import_scans
    if name == "import_qi":
        from mechscape.application.processing.import_qi import import_qi

        return import_qi
    if name == "register":
        from mechscape.application.registration import register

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
