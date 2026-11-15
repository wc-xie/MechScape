"""
Napari Integration Utilities

Provides utilities for converting omics data to Napari layers and managing
layer groups with atomic transformations.

npe2 plugin hooks (_reader, _writer, _widget) live in this subpackage and
are referenced directly by the napari.yaml manifest via their full dotted
paths.  They are NOT imported here to avoid pulling in Qt at import time
(which would break headless scripts and CLI tools that import omics_io).
"""

from .layer_group import LayerGroup

__all__ = [
    'LayerGroup',
]
