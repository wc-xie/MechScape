"""
MechScape — Mechanomics (AFM) spatial pre-processing.

A headless, standards-aligned pipeline that turns raw BioAFM output into one
``SpatialData`` (OME-NGFF / zarr) store per sample:

    tilt merge  ->  layer generator  ->  coordinate registration

Every stage is a pure, versioned op over the store (``mechscape.preprocess`` and
``mechscape.align``).  The same ops back the CLI (``mechscape run project.yaml``)
and the local web app (``mechscape.server``); no science lives in a GUI.

See ``architecture_redesign/ARCHITECTURE.md`` for the design this implements,
scoped here to the Mechanomics modality.
"""

from ._version import __version__
from importlib import import_module


def __getattr__(name):
    if name in {"Project", "Pipeline", "RunHandle"}:
        value = getattr(import_module("mechscape.sdk"), name)
        globals()[name] = value
        return value
    raise AttributeError(name)

# Coordinate-system names used across the package.  ``stage_um`` is retained as
# the on-disk/public key for compatibility; its coordinates are sample-surface
# positions in micrometres, not raw motor-stage translations.
COORD_STAGE_UM = "stage_um"
COORD_SURFACE_UM = COORD_STAGE_UM
COORD_REGISTERED = "registered"  # frame produced by stage 3 (align)

__all__ = ["Project", "Pipeline", "RunHandle", "__version__", "COORD_STAGE_UM", "COORD_SURFACE_UM", "COORD_REGISTERED"]
