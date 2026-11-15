"""Authenticated sample-library operations, separate from scientific import jobs."""

import asyncio
from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from mechscape.samples import catalog, find_sample_root, update_sample, write_catalog


class CatalogRequest(BaseModel):
    root: str = ""


class MetadataRequest(BaseModel):
    manifest_path: str
    changes: dict[str, str] = Field(default_factory=dict)


def register_sample_routes(app, auth):
    @app.get("/samples", dependencies=[Depends(auth)])
    async def samples(root: str = ""):
        try:
            return await asyncio.to_thread(catalog, root or None)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/samples/catalog", dependencies=[Depends(auth)])
    async def create_catalog(body: CatalogRequest):
        try:
            root = Path(body.root).expanduser().resolve() if body.root else find_sample_root()
            if root is None:
                raise ValueError("Choose a dataset root first")
            report = await asyncio.to_thread(write_catalog, root)
            return {**await asyncio.to_thread(catalog, root), "report": report}
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/samples/metadata", dependencies=[Depends(auth)])
    def metadata(body: MetadataRequest):
        try:
            return update_sample(body.manifest_path, body.changes).model_dump(mode="json")
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
