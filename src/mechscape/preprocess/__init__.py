"""Per-modality preprocessing ops (Mechanomics): the three pipeline stages."""

from mechscape.models.config import (
    BuildLayerConfig,
    ImportQiConfig,
    ImportScansConfig,
    MechPipelineConfig,
    RegisterConfig,
    TiltMergeConfig,
)

__all__ = [
    "BuildLayerConfig",
    "ImportQiConfig",
    "ImportScansConfig",
    "MechPipelineConfig",
    "RegisterConfig",
    "TiltMergeConfig",
    "build_layer",
    "import_qi",
    "import_scans",
    "tilt_merge",
]


def build_layer(*args, **kwargs):
    from mechscape.application.processing.build_layer import build_layer as operation

    return operation(*args, **kwargs)


def import_qi(*args, **kwargs):
    from mechscape.application.processing.import_qi import import_qi as operation

    return operation(*args, **kwargs)


def import_scans(*args, **kwargs):
    from mechscape.application.processing.import_scans import import_scans as operation

    return operation(*args, **kwargs)


def tilt_merge(*args, **kwargs):
    from mechscape.application.processing.tilt_merge import tilt_merge as operation

    return operation(*args, **kwargs)
