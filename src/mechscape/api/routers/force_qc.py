"""QC review commits create reversible exclusions and immutable evidence."""

import asyncio

from fastapi import Depends, HTTPException

from mechscape.application.force_qc import preview_qc
from mechscape.application.processing.curve_workflow import atomic_json
from mechscape.application.processing.features import project_lock
from mechscape.models.project import ForceQcCommit, ForceQcRequest, ForceQcReview, SelectionGroup


def register_qc_routes(app, srv, auth, writable, unkey, document_for, save_document):
    def store_for(key):
        try:
            return srv.get_store(unkey(key))
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    def preview(store, body, document):
        try:
            return preview_qc(store, body, document.groups)
        except (ValueError, KeyError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/projects/{key}/force-qc/preview", dependencies=[Depends(auth)])
    async def qc_preview(key: str, body: ForceQcRequest):
        store = store_for(key)
        result, _ = await asyncio.to_thread(preview, store, body, document_for(store))
        return result

    @app.post("/projects/{key}/force-qc/exclusions", dependencies=[Depends(auth)])
    def qc_commit(key: str, body: ForceQcCommit):
        writable(key)
        if any(
            job.project == key and job.status in {"queued", "running"} for job in srv.jobs.values()
        ):
            raise HTTPException(409, "Wait for the current project job before committing QC")
        store = store_for(key)
        with project_lock(store):
            document = document_for(store)
            result, frozen = preview(store, body.request, document)
            if result["preview_hash"] != body.preview_hash:
                raise HTTPException(409, "QC inputs changed; preview again")
            chosen = sorted(set(body.niche_ids))
            allowed = (
                result["candidate_ids"]
                if body.request.mode == "outlier"
                else result["reviewable_ids"]
            )
            if set(chosen) - set(allowed):
                raise HTTPException(400, "QC selection contains points outside this review")
            if body.classification == "other" and not body.note.strip():
                raise HTTPException(400, "Enter a reason for an Other exclusion")
            name = body.name.strip() or body.classification.replace("_", " ").capitalize()
            group = SelectionGroup(
                name=name,
                color="#cc6677",
                niche_ids=chosen,
                note=body.note.strip(),
                excluded=True,
                exclusion_reason=body.classification,
            )
            review = ForceQcReview(
                group_id=group.id,
                name=name,
                classification=body.classification,
                niche_ids=chosen,
                note=body.note.strip(),
                request=body.request,
                preview_hash=body.preview_hash,
                input_path="",
            )
            directory = store.path / "preprocessing/qc-reviews" / review.id
            directory.mkdir(parents=True, exist_ok=False)
            temporary = directory / ".values.h5ad"
            frozen.write_h5ad(temporary)
            temporary.replace(directory / "values.h5ad")
            review.input_path = str((directory / "values.h5ad").relative_to(store.path))
            atomic_json(directory / "preview.json", result)
            atomic_json(directory / "review.json", review.model_dump())
            group.qc_review_id = review.id
            document.groups.append(group)
            document.qc_reviews.append(review)
            save_document(store, document)
            return {"review": review.model_dump(), "group": group.model_dump()}
