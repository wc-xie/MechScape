from __future__ import annotations
from mechscape.api.context import _unkey, project_lock
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/groups", dependencies=[Depends(auth)])
    def list_groups(key: str) -> list[dict]:
        store = context.srv.get_store(_unkey(key))
        return [group.model_dump() for group in context.document_for(store).groups]

    context.list_groups = list_groups

    @app.post("/projects/{key}/groups", dependencies=[Depends(auth)])
    def create_group(key: str, body: dict) -> dict:
        from mechscape.models.project import SelectionGroup

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        group = SelectionGroup.model_validate(body)
        with project_lock(store):
            document = context.document_for(store)
            document.groups.append(group)
            context.save_document(store, document)
        return group.model_dump()

    context.create_group = create_group

    @app.put("/projects/{key}/groups/{group_id}", dependencies=[Depends(auth)])
    def update_group(key: str, group_id: str, body: dict) -> dict:
        from mechscape.models.project import SelectionGroup, utc_now

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        with project_lock(store):
            document = context.document_for(store)
            index = next(
                (i for (i, item) in enumerate(document.groups) if item.id == group_id), None
            )
            if index is None:
                raise HTTPException(404, "no such selection group")
            payload = document.groups[index].model_dump()
            payload.update(body)
            payload.update(id=group_id, updated_at=utc_now())
            document.groups[index] = SelectionGroup.model_validate(payload)
            context.save_document(store, document)
            return document.groups[index].model_dump()

    context.update_group = update_group

    @app.delete("/projects/{key}/groups/{group_id}", dependencies=[Depends(auth)])
    def delete_group(key: str, group_id: str) -> dict:
        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        with project_lock(store):
            document = context.document_for(store)
            original = len(document.groups)
            document.groups = [item for item in document.groups if item.id != group_id]
            if len(document.groups) == original:
                raise HTTPException(404, "no such selection group")
            context.save_document(store, document)
        return {"deleted": group_id}

    context.delete_group = delete_group

    @app.get("/projects/{key}/workspace", dependencies=[Depends(auth)])
    def get_workspace(key: str) -> dict:
        store = context.srv.get_store(_unkey(key))
        return context.document_for(store).model_dump()

    context.get_workspace = get_workspace

    @app.put("/projects/{key}/workspace/view", dependencies=[Depends(auth)])
    def save_view_state(key: str, body: dict) -> dict:
        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        with project_lock(store):
            document = context.document_for(store)
            document.view_state = body
            context.save_document(store, document)
        return document.view_state

    context.save_view_state = save_view_state
