"""One explicit catalog; handlers reuse the existing scientific implementations."""

from __future__ import annotations
from pathlib import Path
from typing import Any, Literal
from pydantic import Field, create_model
from mechscape.models.execution import Parameters, ObservationQuery
from mechscape.models.project import (
    AnalysisRequest,
    AnnotationDocument,
    CohortManifest,
    FitRequest,
    ForceQcRequest,
    ForceQcCommit,
    SelectionGroup,
)
from mechscape.models.recipes import PreprocessRecipe
from mechscape.models.config import (
    TiltMergeConfig,
    ImportScansConfig,
    ImportQiConfig,
    BuildLayerConfig,
    RegisterConfig,
)
from .catalog import OperationCatalog, OperationSpec


class Source(Parameters):
    source: Path


class ImageSource(Source):
    name: str = ""
    series: int = 0
    storage_mode: Literal["linked"] = "linked"
    pixel_size_x_um: float | None = Field(None, gt=0)
    pixel_size_y_um: float | None = Field(None, gt=0)


class ProcessCurves(Source):
    recipe: PreprocessRecipe
    selected_ids: list[str] = Field(default_factory=list)
    retention: Literal["managed", "linked"] = "managed"
    retry_run: str | None = None


class ImportSample(Source):
    processing_mode: Literal["workflow", "jpk_tsv"] = "workflow"
    processed_dir: Path | None = None
    selected_modality_ids: list[str] = Field(default_factory=list)
    selected_collection_ids: list[str] = Field(default_factory=list)
    recipe: PreprocessRecipe | None = None
    use_gpu: bool = False


class ActivateTransform(Parameters):
    layer_id: str
    transform_id: str | None = None


class Interpolation(Parameters):
    channel: str
    collection_id: str
    provider_id: str = "spatial_interpolation_v1"
    frequency_hz: float | None = None
    method: Literal["linear", "nearest", "cubic"] = "linear"
    spacing_um: float | None = Field(None, gt=0)


class Activate(Parameters):
    id: str


class PublishFeatures(Parameters):
    run_id: str
    name: str = ""
    feature_ids: list[str] | None = None
    expected_revision: str
    preview_hash: str
    activate: bool = True


class SpatialRegistration(Parameters):
    layer_id: str
    method: Literal["affine", "manual_affine", "tps", "similarity", "euclidean"] = "affine"
    source_points: list[list[float]] = Field(default_factory=list)
    target_points: list[list[float]] = Field(default_factory=list)
    affine: list[list[float]] | None = None
    smoothing: float = Field(0, ge=0)


class MicroscopyRegistration(Parameters):
    layer_id: str
    method: Literal["manual", "affine", "tps"] = "manual"
    affine: list[list[float]] | None = None
    source_points_px: list[list[float]] = Field(default_factory=list)
    target_points: list[list[float]] = Field(default_factory=list)
    smoothing: float = Field(1.0, ge=0)
    target_kind: str = "mechanomics"


class AutomaticRegistration(Parameters):
    layer_id: str
    provider_id: str = "transmodality_mi_v1"
    variant: Literal["affine", "deformable"] = "affine"


class Export(Parameters):
    output: Path
    format: Literal["csv", "parquet", "snapshot", "png", "svg", "groups", "recipe"] = "csv"
    compact: bool = False
    channel: str = ""
    pipeline: dict[str, Any] | None = None


def catalog():
    result = OperationCatalog()

    def add(
        id,
        model,
        handler,
        *,
        aliases=(),
        mutates=True,
        scope="workspace",
        preview=None,
        version="1.0.0",
        cacheable=False,
    ):
        result.add(
            OperationSpec(
                id,
                version,
                model,
                handler,
                mutates=mutates,
                scope=scope,
                preview=preview,
                cacheable=cacheable,
            ),
            aliases,
        )
        if preview is not None:

            def preview_job(context, parameters, inputs, target=id):
                return context.project.preview(
                    target, parameters.model_dump(mode="json"), _context=context
                ).model_dump(mode="json")

            result.add(OperationSpec(id + ".preview", version, model, preview_job, mutates=False))

    def stage(name):
        def run(ctx, params, inputs):
            if name == "register":
                from .registration import register as fn
            else:
                from importlib import import_module

                fn = getattr(import_module("mechscape.application.processing." + name), name)
            ctx.check_cancelled()
            return fn(ctx.store, params, force=ctx.force, qc=ctx.qc)

        return run

    for name, model in [
        ("tilt_merge", TiltMergeConfig),
        ("import_scans", ImportScansConfig),
        ("import_qi", ImportQiConfig),
        ("build_layer", BuildLayerConfig),
    ]:
        add("mechanomics." + name, model, stage(name), aliases=(name,), scope="store")
    # Mechanomics registration is previewed on a disposable store by the SDK.
    add(
        "mechanomics.register",
        RegisterConfig,
        stage("register"),
        aliases=("register",),
        scope="store",
        preview=stage("register"),
    )

    def discover(ctx, p, inputs):
        from .imports.multimodal import discover

        return discover(p.source)

    add("project.discover", Source, discover, mutates=False)

    def import_sample(ctx, p, inputs):
        from .imports.inspection import inspect_import
        from .imports.multimodal import discover, selected_sources, import_modality

        discovery = discover(p.source)
        selected = (
            selected_sources(discovery, p.selected_modality_ids)
            if p.selected_modality_ids
            else [s for s in discovery["modalities"] if s["supported"]]
        )
        inspection = inspect_import(
            p.source,
            processing_mode=p.processing_mode,
            processed_dir=p.processed_dir,
            selected_collection_ids=p.selected_collection_ids,
        )
        blockers = [e for e in inspection["errors"] if "destination" not in e.lower()]
        if blockers:
            raise ValueError("; ".join(blockers))
        stages = {}
        if inspection["tiling_folder"]:
            cfg = TiltMergeConfig(tiling_folder=inspection["tiling_folder"], use_gpu=p.use_gpu)
            stages["tilt_merge"] = stage("tilt_merge")(ctx, cfg, {})
        cfg = ImportScansConfig(
            base_dir=inspection["base_dir"],
            processed_dir=p.processed_dir,
            require_processed=p.processing_mode == "jpk_tsv",
            selected_collection_ids=p.selected_collection_ids,
            run_fitting=False,
        )
        stages["import_scans"] = stage("import_scans")(ctx, cfg, {})
        if inspection["import_qi"] and inspection["qi_folder"]:
            stages["import_qi"] = stage("import_qi")(
                ctx, ImportQiConfig(qi_folder=inspection["qi_folder"]), {}
            )
        if p.recipe:
            stages["preprocess"] = curves(
                ctx,
                ProcessCurves(
                    source=p.source, recipe=p.recipe, selected_ids=p.selected_collection_ids
                ),
                {},
            )
        modalities = []
        for source in selected:
            ctx.check_cancelled()
            if source["modality"] in {"mechanomics", "single_cell"}:
                continue
            modalities.append(import_modality(ctx.store, source, cancelled=ctx.cancelled))
        return dict(stages=stages, modalities=modalities, warnings=inspection["warnings"])

    add("project.import", ImportSample, import_sample, scope="store")

    def importer(module):
        def run(ctx, p, inputs):
            from importlib import import_module
            from mechscape.io.workspace import load_workspace, save_workspace
            from mechscape.models.project import PluginDependency

            layer = import_module(module).import_source(
                ctx.store, p.source, cancelled=ctx.cancelled
            )
            doc = load_workspace(ctx.store.path)
            if not any(item.id == layer.id for item in doc.modality_layers):
                doc.modality_layers.append(layer)
            if layer.plugin_id and not any(
                item.id == layer.plugin_id and item.version == layer.plugin_version
                for item in doc.plugin_dependencies
            ):
                doc.plugin_dependencies.append(
                    PluginDependency(
                        id=layer.plugin_id,
                        version=layer.plugin_version,
                        sha256=layer.plugin_sha256 or "",
                    )
                )
            save_workspace(ctx.store.path, doc)
            return layer.model_dump(mode="json")

        return run

    add(
        "spatial.transcriptomics.import",
        Source,
        importer("mechscape.io.spatial_transcriptomics"),
        scope="store",
    )
    add(
        "spatial.metabolomics.import",
        Source,
        importer("mechscape.io.scils"),
        scope="store",
        aliases=("scils.import",),
    )

    def image(ctx, p, inputs):
        from .services import add_microscopy

        body = p.model_dump(exclude_none=True)
        body["path"] = str(body.pop("source"))
        return add_microscopy(ctx.store, body)

    add("spatial.microscopy.import", ImageSource, image, scope="store")

    def curves(ctx, p, inputs):
        from .processing.curve_workflow import run_batch

        return run_batch(
            ctx.store,
            p.source,
            p.recipe,
            p.selected_ids,
            retention=p.retention,
            retry_run=p.retry_run,
            cancelled=ctx.cancelled,
            progress=ctx.progress,
        )

    def curve_preview(ctx, p, inputs):
        from .processing.curve_workflow import preview_recipe

        return preview_recipe(
            p.source, p.recipe, p.selected_ids, store=ctx.store, cancelled=ctx.cancelled
        )

    add(
        "mechanomics.preprocess",
        ProcessCurves,
        curves,
        preview=curve_preview,
        scope="store",
        version="1.3.0",
    )

    def activate_curves(ctx, p, inputs):
        from .processing.curve_workflow import activate_run

        return activate_run(ctx.store, p.id)

    add("mechanomics.preprocess.activate", Activate, activate_curves, scope="store")

    def publish(ctx, p, inputs):
        from .processing.features import publish_set

        return publish_set(
            ctx.store, **p.model_dump(), cancelled=ctx.cancelled, progress=ctx.progress
        )

    add("mechanomics.features.publish", PublishFeatures, publish, scope="store")

    def refit(ctx, p, inputs):
        from mechscape.io.curves import refit_site
        from mechscape.io.workspace import load_workspace, save_workspace

        fit = refit_site(ctx.store, p)
        doc = load_workspace(ctx.store.path)
        doc.fits.append(fit)
        save_workspace(ctx.store.path, doc)
        return fit.model_dump(mode="json")

    add("mechanomics.refit", FitRequest, refit)

    def qc_preview(ctx, p, inputs):
        from .force_qc import preview_qc
        from mechscape.io.workspace import load_workspace

        return preview_qc(ctx.store, p, load_workspace(ctx.store.path).groups)[0]

    add("mechanomics.qc.preview", ForceQcRequest, qc_preview, mutates=False)

    def qc_commit(ctx, p, inputs):
        from .services import commit_qc

        return commit_qc(ctx.store, p)

    add("mechanomics.qc.exclude", ForceQcCommit, qc_commit)

    def spatial_preview(ctx, p, inputs):
        from mechscape.io.workspace import load_workspace
        from mechscape.io.spatial_transcriptomics import registration_preview

        layer = next(
            (v for v in load_workspace(ctx.store.path).modality_layers if v.id == p.layer_id), None
        )
        if layer is None:
            raise KeyError(p.layer_id)
        return registration_preview(
            layer,
            p.source_points,
            p.target_points,
            method=p.method,
            affine=p.affine,
            smoothing=p.smoothing,
        )

    def spatial_commit(ctx, p, inputs):
        from mechscape.io.spatial_transcriptomics import commit_registration

        return commit_registration(
            ctx.store, p.layer_id, spatial_preview(ctx, p, inputs)
        ).model_dump(mode="json")

    add("spatial.register", SpatialRegistration, spatial_commit, preview=spatial_preview)

    def image_preview(ctx, p, inputs):
        from mechscape.io.microscopy import _layer
        from mechscape.science.registration.image import fit_registration

        _layer(ctx.store, p.layer_id)
        affine, tps, metrics = fit_registration(p.model_dump())
        return dict(affine=affine.tolist(), thin_plate_spline=tps, metrics=metrics)

    def register_image(ctx, p, inputs):
        from .services import register_microscopy

        return register_microscopy(ctx.store, p.layer_id, p.model_dump())

    add(
        "spatial.microscopy.register",
        MicroscopyRegistration,
        register_image,
        preview=image_preview,
        scope="store",
    )

    def auto_preview(ctx, p, inputs):
        from mechscape.io.microscopy import auto_registration_preflight
        from mechscape.science.registration.auto_registration import get_provider

        layer = auto_registration_preflight(ctx.store, p.layer_id)
        provider = get_provider(p.provider_id)
        return provider.run(
            ctx.store,
            layer,
            progress=lambda phase, fraction, message: ctx.progress(message, fraction, phase=phase),
            cancelled=ctx.cancelled,
        )

    def auto_commit(ctx, p, inputs):
        from mechscape.io.microscopy import apply_auto_registration

        if ctx.preview_result is None:
            raise ValueError("Preview automatic registration before committing")
        return apply_auto_registration(ctx.store, p.layer_id, ctx.preview_result, p.variant)

    add(
        "spatial.microscopy.auto",
        AutomaticRegistration,
        auto_commit,
        preview=auto_preview,
        scope="store",
    )

    def activate_transform(ctx, p, inputs):
        from mechscape.io.spatial_transcriptomics import activate_registration

        return activate_registration(ctx.store, p.layer_id, p.transform_id).model_dump(mode="json")

    add("spatial.registration.activate", ActivateTransform, activate_transform)

    def analysis(ctx, p, inputs):
        from .services import analyze

        return analyze(ctx.store, p, cancelled=ctx.cancelled)

    add("project.analyze", AnalysisRequest, analysis)
    for kind in ["pca", "cluster", "group_compare", "correlation", "moran", "variogram"]:

        def run(ctx, p, inputs, kind=kind):
            return analysis(ctx, p.model_copy(update={"kind": kind}), inputs)

        # kind remains explicit in the shared legacy request contract.
        model = create_model(
            "Analysis" + kind.title().replace("_", ""),
            __base__=AnalysisRequest,
            kind=(Literal[kind], kind),
        )
        add("analysis." + kind, model, run, aliases=(kind,))

    def annotations(ctx, p, inputs):
        from .services import save_annotations

        return save_annotations(ctx.store, p)

    add("project.annotations.save", AnnotationDocument, annotations)

    def save_item(collection):
        def run(ctx, p, inputs):
            from mechscape.io.workspace import load_workspace, save_workspace

            if collection == "cohorts":
                from .cohorts import validate

                validate(p)
            doc = load_workspace(ctx.store.path)
            values = getattr(doc, collection)
            values[:] = [value for value in values if value.id != p.id] + [p]
            save_workspace(ctx.store.path, doc)
            return p.model_dump(mode="json")

        return run

    add("project.groups.save", SelectionGroup, save_item("groups"))
    add("project.cohorts.save", CohortManifest, save_item("cohorts"))

    def cohort_summary(ctx, p, inputs):
        from .cohorts import summarize

        return summarize(ctx.store, p.id)

    add("project.cohorts.summary", Activate, cohort_summary, mutates=False)

    def interpolate(ctx, p, inputs):
        from .interpolation import run_interpolation

        return run_interpolation(
            ctx.store,
            p.model_dump(exclude_none=True),
            progress=lambda stage, value, message: ctx.progress(message, value, stage=stage),
            cancelled=ctx.cancelled,
        )

    add("spatial.interpolate", Interpolation, interpolate, scope="store")

    def query(ctx, p, inputs):
        from .services import query_observations

        return query_observations(ctx.store, p)

    add("project.query", ObservationQuery, query, mutates=False)

    def export(ctx, p, inputs):
        return export_result(ctx.store, p)

    add("project.export", Export, export, mutates=False)
    return result


def export_result(store, p):
    from mechscape.io.workspace import load_workspace
    from mechscape.io.atomic import atomic_json

    if p.format == "snapshot":
        p = p.model_copy(update={"output": p.output.with_suffix(".mscape")})
    if p.output.resolve().is_relative_to(store.path.resolve()):
        raise ValueError("Exports must be outside the scientific store")
    p.output.parent.mkdir(parents=True, exist_ok=True)
    if p.output.exists():
        raise FileExistsError(p.output)
    if p.format == "snapshot":
        from mechscape.io.snapshot import create_snapshot

        create_snapshot(store, p.output, compact=p.compact)
    elif p.format == "groups":
        atomic_json(
            p.output, [g.model_dump(mode="json") for g in load_workspace(store.path).groups]
        )
    elif p.format == "recipe":
        from mechscape.models.execution import PipelineDocument

        atomic_json(p.output, PipelineDocument.model_validate(p.pipeline).model_dump(mode="json"))
    elif p.format in {"csv", "parquet"}:
        from .processing.features import parameter_table
        import pandas as pd
        from scipy.sparse import issparse

        table = parameter_table(store)
        frame = pd.DataFrame(
            table.X.toarray() if issparse(table.X) else table.X,
            columns=table.var_names,
            index=table.obs_names,
        )
        frame.index.name = "niche_id"
        for i, key in enumerate(["x_um", "y_um"]):
            frame.insert(i, key, table.obsm["spatial"][:, i])
        if p.format == "csv":
            frame.to_csv(p.output)
        else:
            frame.to_parquet(p.output)
    else:
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt
        from .processing.features import parameter_table

        table = parameter_table(store)
        channel = p.channel or str(table.var_names[0])
        values = table[:, [channel]].X
        if hasattr(values, "toarray"):
            values = values.toarray()
        fig, ax = plt.subplots()
        xy = table.obsm["spatial"]
        points = ax.scatter(xy[:, 0], xy[:, 1], c=values.ravel(), cmap="cividis", s=6)
        ax.set_aspect("equal")
        ax.set_xlabel("x (µm)")
        ax.set_ylabel("y (µm)")
        fig.colorbar(points, ax=ax, label=channel)
        fig.savefig(p.output, format=p.format)
        plt.close(fig)
    return dict(path=str(p.output), format=p.format)
