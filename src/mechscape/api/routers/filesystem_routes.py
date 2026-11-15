from __future__ import annotations
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/fs/roots", dependencies=[Depends(auth)])
    def fs_roots_ep() -> dict:
        from mechscape.api.filesystem import fs_roots

        return fs_roots()

    context.fs_roots_ep = fs_roots_ep

    @app.get("/fs", dependencies=[Depends(auth)])
    def fs_list(path: str) -> dict:
        from mechscape.api.filesystem import list_dir

        try:
            return list_dir(path)
        except (FileNotFoundError, NotADirectoryError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.fs_list = fs_list
