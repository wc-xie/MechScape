from __future__ import annotations
from mechscape.api.context import _key, _unkey, parameter_table
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/cohorts", dependencies=[Depends(auth)])
    def list_cohorts(key: str) -> list[dict]:
        store = context.srv.get_store(_unkey(key))
        return [item.model_dump() for item in context.document_for(store).cohorts]

    context.list_cohorts = list_cohorts

    def validate_cohort_sources(cohort):
        from mechscape.application.cohorts import validate

        try:
            return validate(cohort)
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.validate_cohort_sources = validate_cohort_sources

    @app.post("/projects/{key}/cohorts", dependencies=[Depends(auth)])
    def create_cohort(key: str, body: dict) -> dict:
        from mechscape.models.project import CohortManifest

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        try:
            cohort = CohortManifest.model_validate(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not cohort.samples:
            raise HTTPException(400, "a cohort needs at least one sample")
        available = context.validate_cohort_sources(cohort)
        document = context.document_for(store)
        document.cohorts.append(cohort)
        context.save_document(store, document)
        payload = cohort.model_dump()
        payload["shared_channels"] = sorted(available)
        return payload

    context.create_cohort = create_cohort

    @app.put("/projects/{key}/cohorts/{cohort_id}", dependencies=[Depends(auth)])
    def update_cohort(key: str, cohort_id: str, body: dict) -> dict:
        from mechscape.models.project import CohortManifest, utc_now

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        document = context.document_for(store)
        index = next((i for (i, item) in enumerate(document.cohorts) if item.id == cohort_id), None)
        if index is None:
            raise HTTPException(404, "no such cohort")
        payload = document.cohorts[index].model_dump()
        payload.update(body)
        payload.update(id=cohort_id, updated_at=utc_now())
        try:
            updated = CohortManifest.model_validate(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        context.validate_cohort_sources(updated)
        document.cohorts[index] = updated
        context.save_document(store, document)
        return document.cohorts[index].model_dump()

    context.update_cohort = update_cohort

    @app.get("/projects/{key}/cohorts/{cohort_id}/summary", dependencies=[Depends(auth)])
    def cohort_summary(key: str, cohort_id: str) -> dict:
        import numpy as np

        store = context.srv.get_store(_unkey(key))
        cohort = next(
            (item for item in context.document_for(store).cohorts if item.id == cohort_id), None
        )
        if cohort is None:
            raise HTTPException(404, "no such cohort")
        opened = []
        shared: set[str] | None = None
        for sample in cohort.samples:
            if not sample.included:
                continue
            sample_store = context.srv.open_store(sample.project_path)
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
            matrix = (
                np.asarray(adata[:, shared_names].X, dtype=float)
                if shared_names
                else np.empty((adata.n_obs, 0))
            )
            samples.append(
                {
                    "sample_id": sample.sample_id,
                    "condition": sample.condition,
                    "batch": sample.batch,
                    "project_key": _key(sample_store.path),
                    "n_sites": int(adata.n_obs),
                    "medians": {
                        name: float(value) if np.isfinite(value) else None
                        for (name, value) in zip(
                            shared_names,
                            np.nanmedian(matrix, axis=0)
                            if adata.n_obs
                            else np.full(len(shared_names), np.nan),
                        )
                    },
                    "missing_fraction": {
                        name: float(np.mean(~np.isfinite(matrix[:, index])))
                        if adata.n_obs
                        else None
                        for (index, name) in enumerate(shared_names)
                    },
                }
            )
        return {"cohort": cohort.model_dump(), "shared_channels": shared_names, "samples": samples}

    context.cohort_summary = cohort_summary
