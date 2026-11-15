"""
``project.yaml`` — a small, pydantic-validated, versioned document that points at
the raw inputs, the store, and the stage configs.  Replaces the ad-hoc
``project_config`` dict of the legacy tools.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from mechscape.preprocess.config import (
    BuildLayerConfig,
    ImportQiConfig,
    ImportScansConfig,
    MechPipelineConfig,
    RegisterConfig,
    TiltMergeConfig,
)


def load_project(path: str | Path) -> MechPipelineConfig:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"project file not found: {path}")
    if not path.is_file():
        raise ValueError(
            f"{path} is a directory, not a project.yaml. Pass the path to a project file "
            f"(create one with `mechscape new <tiling_folder> <base_dir>`)."
        )
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "mechscape_project" in raw:
        raw = raw["mechscape_project"]
    base = path.parent.resolve()

    def _resolve(val: str) -> str:
        p = Path(val)
        if p.is_absolute():
            return str(p)
        rel_to_proj = (base / p).resolve()
        if raw.get("schema_version") == "0.2" or rel_to_proj.exists():
            return str(rel_to_proj)
        return str((Path.cwd() / p).resolve())

    if "store_path" in raw:
        raw["store_path"] = _resolve(raw["store_path"])
    for stage, key in (
        ("tilt_merge", "tiling_folder"),
        ("import_scans", "base_dir"),
        ("import_scans", "processed_dir"),
        ("build_layer", "base_dir"),
        ("build_layer", "qi_folder"),
        ("import_qi", "qi_folder"),
    ):
        blk = raw.get(stage)
        if isinstance(blk, dict) and key in blk:
            blk[key] = _resolve(blk[key])
    return MechPipelineConfig.model_validate(raw)


def write_project(config: MechPipelineConfig, path: str | Path) -> Path:
    path = Path(path)
    payload = {"mechscape_project": config.model_dump(mode="json", exclude_none=True, by_alias=True)}
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path


def project_template(
    sample_id: str,
    store_path: str | Path,
    tiling_folder: str | Path,
    base_dir: str | Path,
) -> MechPipelineConfig:
    """A ready-to-run config for a standard Mechanomics sample."""
    return MechPipelineConfig(
        sample_id=sample_id,
        store_path=Path(store_path),
        tilt_merge=TiltMergeConfig(tiling_folder=Path(tiling_folder)),
        import_scans=ImportScansConfig(base_dir=Path(base_dir)),
        registration=RegisterConfig(method="landmark_affine"),
    )
