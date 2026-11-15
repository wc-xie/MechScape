"""Shared scientific use cases consumed by SDK, HTTP, and CLI adapters."""

from __future__ import annotations
import numpy as np
from mechscape.models.project import AnalysisRun, ForceQcReview, SelectionGroup
from mechscape.io.workspace import load_workspace, save_workspace
from mechscape.io.atomic import atomic_json
from mechscape.errors import ConflictError


def analyze(store, request, *, cancelled=lambda: False):
    from .analysis_inputs import prepare_inputs, save_input_snapshot

    doc = load_workspace(store.path)
    table, frozen_request, groups, snapshot = prepare_inputs(store, request, doc.groups)
    run = AnalysisRun(
        kind=request.kind,
        name=request.name.strip() or request.kind.replace("_", " ").title(),
        channels=frozen_request.channels,
        group_ids=request.group_ids,
        params=request.params,
        seed=request.seed,
        input_snapshot=snapshot,
    )
    run.result = compute_guided(table, frozen_request, groups)
    if cancelled():
        from mechscape.errors import CancelledError

        raise CancelledError("Analysis cancelled before publication")
    run.input_snapshot["values_path"] = save_input_snapshot(store, run.id, table, snapshot)
    doc = load_workspace(store.path)
    doc.analyses.append(run)
    save_workspace(store.path, doc)
    return run.model_dump(mode="json")


def compute_guided(table, request, groups):
    from mechscape.science.analysis.guided import run_guided_analysis

    return run_guided_analysis(table, request, groups)


def publish_custom_result(store, record):
    doc = load_workspace(store.path)
    doc.analyses.append(
        AnalysisRun(
            id=record.id,
            kind=record.operation,
            name=record.operation,
            result=record.result,
            params=record.parameters,
            input_snapshot={"sdk_run_id": record.id, **record.provenance},
        )
    )
    save_workspace(store.path, doc)


def register_microscopy(store, layer_id, body):
    from mechscape.io.microscopy import register_layer, catalog_json

    result = register_layer(store, layer_id, body)
    revision = next(
        item["registration_revision"]
        for item in catalog_json(store)["layers"]
        if item["id"] == layer_id
    )
    document = load_workspace(store.path)
    for item in document.modality_layers:
        if item.id == layer_id:
            item.transform_ids.append(f"{layer_id}:{revision}")
            item.metadata["registration_pending"] = False
    save_workspace(store.path, document)
    return result


def add_microscopy(store, body):
    from mechscape.io.microscopy import add_linked_layer
    from mechscape.models.project import ModalityLayer, PluginDependency

    layer = add_linked_layer(store, body)
    if layer["format"] == "ome-tiff":
        document = load_workspace(store.path)
        document.modality_layers = [
            item for item in document.modality_layers if item.id != layer["id"]
        ]
        document.modality_layers.append(
            ModalityLayer(
                id=layer["id"],
                modality="multiplex_if",
                name=layer["name"],
                element_keys=[],
                coordinate_system=f"microscopy_{layer['id']}_px",
                unit="um"
                if layer.get("pixel_size_x_um") and layer.get("pixel_size_y_um")
                else "source pixels",
                calibrated=bool(layer.get("pixel_size_x_um") and layer.get("pixel_size_y_um")),
                source_reference=layer["source_path"],
                plugin_id="org.mechscape.multiplexif",
                plugin_version="1.0.0",
                metadata=dict(
                    channels=layer["channels"], width=layer["width"], height=layer["height"]
                ),
            )
        )
        if not any(
            item.id == "org.mechscape.multiplexif" and item.version == "1.0.0"
            for item in document.plugin_dependencies
        ):
            document.plugin_dependencies.append(
                PluginDependency(id="org.mechscape.multiplexif", version="1.0.0", sha256="")
            )
        save_workspace(store.path, document)
    return layer


def commit_qc(store, request):
    from .force_qc import preview_qc

    doc = load_workspace(store.path)
    result, frozen = preview_qc(store, request.request, doc.groups)
    if result["preview_hash"] != request.preview_hash:
        raise ConflictError("QC inputs changed; preview again")
    chosen = sorted(set(request.niche_ids))
    allowed = (
        result["candidate_ids"] if request.request.mode == "outlier" else result["reviewable_ids"]
    )
    if set(chosen) - set(allowed):
        raise ValueError("QC selection contains points outside this review")
    if request.classification == "other" and not request.note.strip():
        raise ValueError("Enter a reason for an Other exclusion")
    name = request.name.strip() or request.classification.replace("_", " ").capitalize()
    group = SelectionGroup(
        name=name,
        color="#cc6677",
        niche_ids=chosen,
        note=request.note.strip(),
        excluded=True,
        exclusion_reason=request.classification,
    )
    review = ForceQcReview(
        group_id=group.id,
        name=name,
        classification=request.classification,
        niche_ids=chosen,
        note=request.note.strip(),
        request=request.request,
        preview_hash=request.preview_hash,
        input_path="",
    )
    directory = store.path / "force_qc" / review.id
    directory.mkdir(parents=True, exist_ok=False)
    frozen.write_h5ad(directory / "values.h5ad")
    review.input_path = str((directory / "values.h5ad").relative_to(store.path))
    atomic_json(directory / "preview.json", result)
    atomic_json(directory / "review.json", review.model_dump(mode="json"))
    group.qc_review_id = review.id
    doc.groups.append(group)
    doc.qc_reviews.append(review)
    save_workspace(store.path, doc)
    return dict(review=review.model_dump(mode="json"), group=group.model_dump(mode="json"))


def save_annotations(store, request):
    doc = load_workspace(store.path)
    if request.revision != doc.annotation_revision:
        raise ConflictError("Annotations changed; reload before editing")
    doc.annotations = request.annotations
    doc.annotation_revision += 1
    save_workspace(store.path, doc)
    return dict(
        revision=doc.annotation_revision,
        annotations=[a.model_dump(mode="json") for a in doc.annotations],
    )


def query_observations(store, query):
    if query.layer_id != "mech":
        layer = next(
            (
                item
                for item in load_workspace(store.path).modality_layers
                if item.id == query.layer_id
            ),
            None,
        )
        if layer is None:
            raise KeyError(query.layer_id)
        if layer.modality == "spatial_metabolomics":
            from mechscape.io.scils import spot_observations
        else:
            from mechscape.io.spatial_transcriptomics import spot_observations
        # Apply filtering before pagination, without materializing expression matrices.
        table = store.sdata.tables[layer.element_keys[0]]
        rows = []
        total = 0
        chosen_ids = set(query.site_ids) if query.site_ids is not None else None
        if any(name not in table.var_names for name in query.channels):
            raise ValueError("Unknown expression or feature channel")
        selected_columns = [int(table.var_names.get_loc(name)) for name in query.channels]
        for offset in range(0, table.n_obs, 20000):
            page = spot_observations(store, layer, offset=offset, limit=20000, frame=query.frame)
            for row in page["spots"]:
                identifier = str(row.get("id", row.get("barcode", "")))
                if chosen_ids is not None and identifier not in chosen_ids:
                    continue
                if query.bbox:
                    x, y = row["x"], row["y"]
                    if not (
                        query.bbox[0] <= x <= query.bbox[2] and query.bbox[1] <= y <= query.bbox[3]
                    ):
                        continue
                if query.offset <= total < query.offset + query.limit:
                    if selected_columns:
                        index = int(table.obs_names.get_loc(identifier))
                        values = table.X[index : index + 1, selected_columns]
                        if hasattr(values, "toarray"):
                            values = values.toarray()
                        row.update(
                            {
                                name: float(value)
                                for name, value in zip(query.channels, np.asarray(values).ravel())
                            }
                        )
                    rows.append(row)
                total += 1
        return dict(rows=rows, total=total, offset=query.offset, limit=query.limit)
    from mechscape.models.project import FeatureQuery
    from .processing.features import query_features, QUALITY

    table, names, ids, mask, values, quality = query_features(
        store,
        FeatureQuery(
            channels=query.channels,
            site_ids=query.site_ids,
            bbox=query.bbox,
            offset=query.offset,
            limit=query.limit,
            frequency_hz=query.frequency_hz,
            include_excluded=query.include_excluded,
        ),
    )
    selected = np.flatnonzero(mask)
    coords = np.asarray(table.obsm["spatial"])
    rows = []
    for i in selected[query.offset : query.offset + query.limit]:
        row = dict(niche_id=str(ids[i]), x_um=float(coords[i, 0]), y_um=float(coords[i, 1]))
        for j, name in enumerate(names):
            row[name] = float(values[i, j]) if np.isfinite(values[i, j]) else None
            row[name + ".quality"] = QUALITY[int(quality[i, j])]
            row[name + ".unit"] = str(table.var.loc[name].get("unit", ""))
        rows.append(row)
    return dict(rows=rows, total=len(selected), offset=query.offset, limit=query.limit)
