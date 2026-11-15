"""Composition root for the authenticated local API and feature routers."""

from __future__ import annotations
from types import SimpleNamespace
from mechscape import __version__
from mechscape.api.context import *
from mechscape.api.context import (
    _key,
    _unkey,
    _load_stage_op,
    _STAGE_CONFIGS,
    _start_parent_watchdog,
    _exit_when_stream_closes,
    _exit_when_process_exits,
)


def create_app(token: Optional[str] = None, static_dir: Optional[str | Path] = None):
    from fastapi import Cookie, Depends, FastAPI, HTTPException, Header, WebSocket
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import HTMLResponse, Response

    app = FastAPI(title="mechscape-server", version=__version__)
    app.state.token = token or secrets.token_urlsafe(24)
    app.state.srv = ServerState()
    from mechscape.api.errors import install_errors

    install_errors(app)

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
    from mechscape.api.coordination import install_coordination

    install_coordination(app, srv, _unkey)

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
    context = SimpleNamespace(
        app=app,
        srv=srv,
        auth=auth,
        writable=writable,
        save_document=save_document,
        document_for=document_for,
        load_stage_op=lambda name: _load_stage_op(name),
    )
    from mechscape.api.routers.projects import register_routes as register_projects

    register_projects(app, context)
    from mechscape.api.routers.plugins import register_routes as register_plugins

    register_plugins(app, context)
    from mechscape.api.routers.modalities import register_routes as register_modalities

    register_modalities(app, context)
    from mechscape.api.routers.exports import register_routes as register_exports

    register_exports(app, context)
    from mechscape.api.routers.filesystem_routes import (
        register_routes as register_filesystem_routes,
    )

    register_filesystem_routes(app, context)
    from mechscape.api.routers.imports import register_routes as register_imports

    register_imports(app, context)
    from mechscape.api.routers.jobs import register_routes as register_jobs

    register_jobs(app, context)
    from mechscape.api.routers.observations import register_routes as register_observations

    register_observations(app, context)
    from mechscape.api.routers.registration import register_routes as register_registration

    register_registration(app, context)
    from mechscape.api.routers.microscopy import register_routes as register_microscopy

    register_microscopy(app, context)
    from mechscape.api.routers.interpolations import register_routes as register_interpolations

    register_interpolations(app, context)
    from mechscape.api.routers.workspace import register_routes as register_workspace

    register_workspace(app, context)
    from mechscape.api.routers.annotations import register_routes as register_annotations

    register_annotations(app, context)
    from mechscape.api.routers.curves import register_routes as register_curves

    register_curves(app, context)
    from mechscape.api.routers.analyses import register_routes as register_analyses

    register_analyses(app, context)
    from mechscape.api.routers.cohorts import register_routes as register_cohorts

    register_cohorts(app, context)
    web_root = Path(static_dir).resolve() if static_dir else None
    if web_root and (web_root / "index.html").exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/app", StaticFiles(directory=web_root, html=True), name="desktop-app")

    from mechscape.api.routers.preprocessing import register_preprocessing_routes

    register_preprocessing_routes(app, srv, auth, writable, _unkey)
    from mechscape.api.routers.features import register_feature_routes

    register_feature_routes(app, srv, auth, writable, _unkey, document_for)
    from mechscape.api.routers.force_qc import register_qc_routes

    register_qc_routes(app, srv, auth, writable, _unkey, document_for, save_document)
    from mechscape.api.routers.samples import register_sample_routes

    register_sample_routes(app, auth)
    from mechscape.api.routers.operations import register_routes as register_operations

    register_operations(app, context)
    return app


def run_server(port: int = 8760, token: Optional[str] = None, host: str = "127.0.0.1") -> None:
    import uvicorn

    _start_parent_watchdog()
    app = create_app(token=token, static_dir=os.environ.get("MECHSCAPE_WEB_DIST"))
    print(f"\n  mechscape-server  http://{host}:{port}")
    print(f"  token: {app.state.token}\n")
    uvicorn.run(app, host=host, port=port, log_level="info")
