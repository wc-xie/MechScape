from __future__ import annotations
from mechscape.api.context import RegisterConfig, _unkey
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/registration/providers", dependencies=[Depends(auth)])
    def registration_providers() -> dict:
        from mechscape.science.registration.auto_registration import provider_catalog

        return {"providers": provider_catalog()}

    context.registration_providers = registration_providers

    @app.post("/projects/{key}/register", dependencies=[Depends(auth)])
    def do_register(key: str, body: dict) -> dict:
        context.writable(key)
        path = _unkey(key)
        store = context.srv.get_store(path)
        cfg = RegisterConfig(
            method=body.get("method", "landmark_affine"),
            image_landmarks_px=[tuple(p) for p in body.get("image_px", [])],
            site_landmarks_um=[tuple(p) for p in body.get("site_um", [])],
            translate_um=tuple(body.get("translate_um", (0.0, 0.0))),
            rotation_deg=body.get("rotation_deg", 0.0),
            tps_smoothing=body.get("tps_smoothing", 1.0),
        )
        from mechscape.application.registration import register as _register

        try:
            metrics = _register(store, cfg, force=True)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        context.srv.reload(path)
        return metrics

    context.do_register = do_register
