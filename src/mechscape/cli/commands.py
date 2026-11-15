"""
``mechscape`` command-line interface.

    mechscape new       <tiling_folder> <base_dir>        # write a project.yaml
    mechscape run       <project.yaml>                    # tilt_merge -> build_layer -> register
    mechscape merge     <tiling_folder>  --store ...      # stage 1 only
    mechscape build-layer <base_dir>     --store ...      # stage 2 only
    mechscape register  <store.mscape.zarr> --method ...  # stage 3 only
    mechscape migrate   <OmicsLayer.yaml> [--out ...]     # legacy YAML -> .mscape.zarr
    mechscape export    <store.mscape.zarr>               # store -> legacy OmicsLayer.yaml
    mechscape info      <store.mscape.zarr>               # inspect a store
    mechscape serve     [--port 8760]                     # local web service
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False, help="Mechanomics (AFM) spatial pre-processing.")


@app.command()
def migrate(
    yaml_path: Path = typer.Argument(..., exists=True, dir_okay=False, help="legacy OmicsLayer YAML"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="output .mscape.zarr path"),
    overwrite: bool = typer.Option(False, "--overwrite"),
) -> None:
    """Convert a legacy ``{project}_OmicsLayer.yaml`` into a SpatialData store."""
    from mechscape.migrate import migrate_layer

    store = migrate_layer(yaml_path, out, overwrite=overwrite)
    typer.echo(f"wrote {store.path}")
    _print_info(store)


@app.command()
def info(store_path: Path = typer.Argument(..., exists=True, help=".mscape.zarr store")) -> None:
    """Print a summary of a store."""
    from mechscape.io.store import MechStore

    _print_info(MechStore.open(store_path))


@app.command()
def merge(
    tiling_folder: Path = typer.Argument(..., exists=True, file_okay=False),
    store_path: Path = typer.Option(..., "--store", "-s", help="target .mscape.zarr"),
    sample_id: Optional[str] = typer.Option(None, "--sample"),
    overlap: str = typer.Option("last", help="last | first | average"),
    resolution: str = typer.Option("auto", help="auto | half | quarter | <pixels/m>"),
    rotation_deg: float = typer.Option(270.0, "--rotation-deg"),
    no_gpu: bool = typer.Option(False, "--no-gpu"),
    downsample: str = typer.Option("10", help="comma-separated downsample factors"),
    force: bool = typer.Option(False, help="ignore the content-hash cache"),
) -> None:
    """Stage 1 - merge BioAFM optical calibration tiles into the store's tissue image."""
    from mechscape.io.store import MechStore
    from mechscape.models.config import TiltMergeConfig
    from mechscape.application.processing.tilt_merge import tilt_merge

    store = (
        MechStore.open(store_path)
        if store_path.exists()
        else MechStore.create(store_path, sample_id or tiling_folder.parent.name)
    )
    try:
        res = float(resolution)
    except ValueError:
        res = resolution  # type: ignore[assignment]
    cfg = TiltMergeConfig(
        tiling_folder=tiling_folder,
        overlap_handling=overlap,  # type: ignore[arg-type]
        use_gpu=not no_gpu,
        tile_rotation_deg=rotation_deg,
        output_resolution=res,
        downsample_factors=tuple(int(x) for x in downsample.split(",")),
    )
    from mechscape import Project
    with Project.open(store.path,mode='r+') as project:
        metrics = project.run('mechanomics.tilt_merge',cfg.model_dump(mode='json'),force=force).result
    typer.echo(f"merge {'skipped (cache hit)' if metrics.get('skipped') else 'done'}: {metrics}")


@app.command("build-layer")
def build_layer_cmd(
    base_dir: Path = typer.Argument(..., exists=True, file_okay=False),
    store_path: Path = typer.Option(..., "--store", "-s"),
    sample_id: Optional[str] = typer.Option(None, "--sample"),
    processed_dir: Optional[Path] = typer.Option(None, "--processed"),
    run_fitting: bool = typer.Option(False, "--run-fitting"),
    aggregate: str = typer.Option("median", help="median | mean"),
    force: bool = typer.Option(False, help="ignore the content-hash cache"),
) -> None:
    """Stage 2 - build the mechanomics AnnData (sites x channels) in the store."""
    from mechscape.io.store import MechStore
    from mechscape.application.processing.build_layer import build_layer
    from mechscape.models.config import BuildLayerConfig

    store = (
        MechStore.open(store_path)
        if store_path.exists()
        else MechStore.create(store_path, sample_id or base_dir.name)
    )
    cfg = BuildLayerConfig(
        base_dir=base_dir,
        processed_dir=processed_dir,
        run_fitting=run_fitting,
        aggregate=aggregate,  # type: ignore[arg-type]
    )
    from mechscape import Project
    with Project.open(store.path,mode='r+') as project:
        metrics = project.run('mechanomics.build_layer',cfg.model_dump(mode='json'),force=force).result
    typer.echo(f"build-layer {'skipped (cache hit)' if metrics.get('skipped') else 'done'}: "
               f"{metrics['n_sites']} sites, {metrics['n_channels']} channels")


@app.command()
def register(
    store_path: Path = typer.Argument(..., exists=True, help=".mscape.zarr store"),
    method: str = typer.Option("landmark_affine", help="manual|landmark_affine|landmark_tps|contour_icp"),
    landmarks: Optional[Path] = typer.Option(
        None, "--landmarks", help="JSON: {image_px: [[x,y]...], site_um: [[x,y]...]}"
    ),
    translate_um: str = typer.Option("0,0", help="manual: 'dx,dy' µm"),
    rotation_deg: float = typer.Option(0.0),
    force: bool = typer.Option(False),
) -> None:
    """Stage 3 - align the tissue image to the sites; writes the `registered` coordinate system."""
    import json as _json

    from mechscape.application.registration import register as _register
    from mechscape.io.store import MechStore
    from mechscape.models.config import RegisterConfig

    kw: dict = {"method": method, "rotation_deg": rotation_deg}
    dx, dy = (float(v) for v in translate_um.split(","))
    kw["translate_um"] = (dx, dy)
    if landmarks:
        lm = _json.loads(landmarks.read_text())
        kw["image_landmarks_px"] = [tuple(p) for p in lm["image_px"]]
        kw["site_landmarks_um"] = [tuple(p) for p in lm["site_um"]]

    store = MechStore.open(store_path)
    from mechscape import Project
    with Project.open(store.path,mode='r+') as project:
        metrics = project.run('mechanomics.register',RegisterConfig(**kw).model_dump(mode='json'),force=force).result
    typer.echo(f"register {'skipped (cache hit)' if metrics.get('skipped') else 'done'}: {metrics}")


@app.command()
def run(
    project: Path = typer.Argument(..., exists=True, dir_okay=False, help="project.yaml"),
    force: bool = typer.Option(False, help="ignore all stage caches"),
    only: Optional[str] = typer.Option(None, help="comma-separated subset of stages"),
    no_qc: bool = typer.Option(False, "--no-qc"),
) -> None:
    """Run the full tilt_merge -> build_layer -> register pipeline from a project.yaml."""
    from mechscape.workflow.project import load_project
    from mechscape import Project, Pipeline
    from mechscape.io.store import MechStore

    cfg = load_project(project)
    if not cfg.store_path.exists():MechStore.create(cfg.store_path,cfg.sample_id)
    pipeline=Pipeline.from_project_config(cfg)
    if only:pipeline.document.steps=[step for step in pipeline.document.steps if step.id in only.split(',')]
    # Rebuild ordering after selecting stages, preserving the CLI's --only behavior.
    for i,step in enumerate(pipeline.document.steps):step.after=[pipeline.document.steps[i-1].id] if i else []
    with Project.open(cfg.store_path,mode='r+') as handle:
        record=handle.run(pipeline,force=force,qc=not no_qc)
    typer.echo(f"pipeline: {cfg.sample_id} -> {cfg.store_path}")
    for name,result in record.result['steps'].items():typer.echo(f"  {name}: {result['status']}")


@app.command("new")
def new_project(
    tiling_folder: Path = typer.Argument(..., exists=True, file_okay=False),
    base_dir: Path = typer.Argument(..., exists=True, file_okay=False),
    out: Path = typer.Option(Path("project.yaml"), "--out", "-o"),
    sample_id: Optional[str] = typer.Option(None, "--sample"),
    store_path: Optional[Path] = typer.Option(None, "--store"),
) -> None:
    """Write a ready-to-run project.yaml for a standard Mechanomics sample."""
    from mechscape.workflow.project import project_template, write_project

    sid = sample_id or base_dir.name
    cfg = project_template(
        sid,
        (store_path or base_dir / f"{sid}.mscape.zarr").resolve(),
        tiling_folder.resolve(),
        base_dir.resolve(),
    )
    write_project(cfg, out)
    typer.echo(f"wrote {out}")


@app.command("execute")
def execute_recipe(
    project: Path = typer.Argument(..., exists=True),
    recipe: Path = typer.Argument(..., exists=True, dir_okay=False),
    resume: Optional[str] = typer.Option(None),
) -> None:
    """Run a portable pipeline using the same services as the SDK and desktop."""
    from mechscape import Project, Pipeline
    with Project.open(project,mode='r+') as handle:
        record=handle.run(Pipeline.load(recipe),resume=resume)
    typer.echo(record.model_dump_json())


@app.command("operations")
def list_operations() -> None:
    """List registered built-in operations and parameter schemas."""
    import json
    from mechscape.application.builtins import catalog
    typer.echo(json.dumps(catalog().list(),indent=2))


@app.command()
def export(
    store_path: Path = typer.Argument(..., exists=True),
    legacy_yaml: bool = typer.Option(True, "--legacy-yaml/--no-legacy-yaml"),
    out: Optional[Path] = typer.Option(None, "--out", "-o"),
) -> None:
    """Export a legacy OmicsLayer.yaml view of the store (for the napari viewer)."""
    from mechscape.io.store import MechStore
    from mechscape.workflow.export import export_legacy_yaml

    if not legacy_yaml:
        raise typer.Exit(_todo("export --no-legacy-yaml"))
    path = export_legacy_yaml(MechStore.open(store_path), out)
    typer.echo(f"wrote {path}")


@app.command()
def serve(
    port: int = typer.Option(8760, help="localhost port"),
    token: Optional[str] = typer.Option(None, help="fixed bearer token (default: random)"),
    project: Optional[Path] = typer.Option(None, "--project", help="open this project.yaml on start"),
) -> None:
    """Start the local web service the browser app talks to."""
    from mechscape.api.app import run_server

    if project is not None:
        import os

        os.environ["MECHSCAPE_OPEN_PROJECT"] = str(project)
    run_server(port=port, token=token)


# --------------------------------------------------------------------------- #
def _todo(name: str) -> int:
    typer.secho(f"`mechscape {name}` is not implemented yet in this build.", fg="yellow")
    return 1


def _print_info(store) -> None:
    sd = store.sdata
    typer.echo(f"  sample:  {store.sample_id}")
    typer.echo(f"  images:  {list(sd.images)}")
    typer.echo(f"  tables:  {list(sd.tables)}")
    typer.echo(f"  shapes:  {list(sd.shapes)}")
    for op, runs in store.provenance().items():
        typer.echo(f"  op {op}: {len(runs)} run(s), latest {runs[-1].get('timestamp', '?')}")


if __name__ == "__main__":
    app()
