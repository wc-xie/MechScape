"""
Base classes for unified omics data model.

Provides common data structures and interfaces for all omics types.
"""

from .omics_layer import (
    OmicsMetadata,
    Channel,
    Niche,
    OmicsLayer,
    ReferenceImage
)
from .spatial_omics_layer import SpatialOmicsLayer

__all__ = [
    'OmicsMetadata',
    'Channel',
    'Niche',
    'OmicsLayer',
    'ReferenceImage',
    'SpatialOmicsLayer',
]
