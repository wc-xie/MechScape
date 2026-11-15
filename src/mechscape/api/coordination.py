"""HTTP adapter for the same project leases and recovery used by the SDK."""

import asyncio
from pathlib import Path
import re
import secrets
from fastapi.responses import JSONResponse
from mechscape.errors import ProjectBusyError, RecoveryRequiredError
from mechscape.io.locking import ProjectLease
from mechscape.io.transactions import ProjectTransaction, require_clean, active_transaction


def install_coordination(app, srv, unkey):
    requests = {}

    @app.middleware("http")
    async def coordinate(request, call_next):
        token = app.state.token
        authorized = (
            secrets.compare_digest(request.headers.get("authorization", ""), f"Bearer {token}")
            or secrets.compare_digest(request.cookies.get("mechscape_session", ""), token)
            or secrets.compare_digest(request.query_params.get("token", ""), token)
        )
        match = re.match(r"^/projects/([^/]+)(/.*)?$", request.url.path)
        if not authorized or not match:
            return await call_next(request)
        key, tail = match.group(1), match.group(2) or ""
        # Polling and cancellation must remain available during a long operation.
        if tail.startswith("/jobs"):
            return await call_next(request)
        try:
            path = Path(unkey(key)).resolve()
        except (ValueError, UnicodeError):
            return await call_next(request)
        if not path.is_dir():
            return await call_next(request)
        # Renderer hydration issues parallel reads. Queue requests in this service
        # before acquiring the OS lease, rather than reporting our own short reads
        # as competing writers. Other processes and retained background jobs still
        # receive the normal nonblocking busy/conflict behavior.
        gate = requests.setdefault(str(path), asyncio.Lock())
        async with gate:
            if tail.startswith(("/runs", "/operations", "/pipelines", "/recovery")):
                return await call_next(request)
            return await coordinate_project(request, call_next, path, tail)

    async def coordinate_project(request, call_next, path, tail):
        transaction = None
        transaction_token = None
        try:
            with ProjectLease(path):
                require_clean(path)
                if str(path) in srv.stores:
                    srv.reload(str(path))
                mutation = request.method in {"POST", "PUT", "PATCH", "DELETE"} and not any(
                    segment in tail
                    for segment in ["/preview", "/inspect", "/query", "/summary", "/preflight"]
                )
                if mutation:
                    if (
                        str(path) in srv.read_only_paths
                        or (path.parent / "snapshot.json").is_file()
                    ):
                        return JSONResponse(
                            {"detail": "snapshot is read-only; create an editable copy first"},
                            status_code=409,
                        )
                    workspace_only = any(
                        tail.startswith(prefix)
                        for prefix in [
                            "/annotations",
                            "/groups",
                            "/workspace",
                            "/cohorts",
                            "/analyses",
                            "/fits",
                            "/force-qc",
                        ]
                    )
                    transaction = ProjectTransaction(
                        path, "workspace" if workspace_only else "store"
                    )
                    transaction.__enter__()
                try:
                    response = await call_next(request)
                except BaseException:
                    if transaction and not transaction.deferred:
                        transaction.__exit__(Exception)
                    raise
                if transaction and not transaction.deferred:
                    transaction.__exit__(Exception if response.status_code >= 400 else None)
                return response
        except (ProjectBusyError, RecoveryRequiredError) as exc:
            body = {"detail": str(exc), "code": type(exc).__name__}
            if isinstance(exc, RecoveryRequiredError) and exc.project_path:
                body["project_path"] = exc.project_path
            return JSONResponse(body, status_code=409)
        finally:
            if transaction_token is not None:
                active_transaction.reset(transaction_token)
