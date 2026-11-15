from __future__ import annotations
from mechscape.api.context import _unkey, project_lock
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/annotations", dependencies=[Depends(auth)])
    def get_annotations(key: str) -> dict:
        document = context.document_for(context.srv.get_store(_unkey(key)))
        return {
            "revision": document.annotation_revision,
            "annotations": [item.model_dump() for item in document.annotations],
        }

    context.get_annotations = get_annotations

    @app.put("/projects/{key}/annotations", dependencies=[Depends(auth)])
    def save_annotations(key: str, body: dict) -> dict:
        from mechscape.models.project import AnnotationDocument

        context.writable(key)
        try:
            request = AnnotationDocument.model_validate(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        store = context.srv.get_store(_unkey(key))
        from mechscape.application.services import save_annotations as save

        with project_lock(store):
            return save(store, request)

    context.save_annotations = save_annotations
