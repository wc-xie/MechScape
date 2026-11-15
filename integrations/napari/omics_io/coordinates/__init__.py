"""
Coordinate system management for spatial multi-omics data.

This module provides explicit coordinate space handling to eliminate confusion
between pixel, world, and physical coordinate systems.
"""

from .coordinate_system import (
    CoordinateSpace,
    CoordinateTransform,
    CoordinateSystem,
    create_identity_transform,
    create_simple_transform
)
from .coordinate_factory import CoordinateFactory

__all__ = [
    'CoordinateSpace',
    'CoordinateTransform',
    'CoordinateSystem',
    'CoordinateFactory',
    'create_identity_transform',
    'create_simple_transform',
]
