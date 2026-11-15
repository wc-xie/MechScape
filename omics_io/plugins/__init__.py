"""
Plugin System for Omics Loaders and Registration Methods

Provides registry-based plugin architecture for extensibility.
"""

from .registry import (
    OmicsLoaderPlugin,
    OmicsRegistry,
    get_omics_registry
)
from .registration_registry import (
    RegistrationMethodPlugin,
    RegistrationRegistry,
    get_registration_registry
)

__all__ = [
    'OmicsLoaderPlugin',
    'OmicsRegistry',
    'get_omics_registry',
    'RegistrationMethodPlugin',
    'RegistrationRegistry',
    'get_registration_registry',
]
