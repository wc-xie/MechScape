"""
Omics Loader Plugins

Implementations of OmicsLoaderPlugin for different omics types.
Each loader handles loading and saving of specific omics data formats.

Supported omics types:
- Mechanomics (AFM): Force-derived measurements from atomic force microscopy
- SpatialTranscriptomics: Gene expression data with spatial coordinates
- SpatialMetabolomics: Mass spectrometry-based metabolite profiling (MALDI, DESI)
- MultiplexIF: Multiplex immunofluorescence whole-slide imaging (SVS)
"""

from .mechanomics_loader import MechanomicsLayer, MechanomicsLoaderPlugin
from .st_loader import SpatialTranscriptomicsLayer, STLoaderPlugin
from .metabolomics_loader import SpatialMetabolomicsLayer, MetabolomicsLoaderPlugin
from .multiplexif_loader import MultiplexIFLayer, MultiplexIFLoaderPlugin

# Auto-register loaders when package is imported
from ..plugins import get_omics_registry

_registry = get_omics_registry()
_registry.register(MechanomicsLoaderPlugin())
_registry.register(STLoaderPlugin())
_registry.register(MetabolomicsLoaderPlugin())
_registry.register(MultiplexIFLoaderPlugin())

__all__ = [
    'MechanomicsLayer',
    'MechanomicsLoaderPlugin',
    'SpatialTranscriptomicsLayer',
    'STLoaderPlugin',
    'SpatialMetabolomicsLayer',
    'MetabolomicsLoaderPlugin',
    'MultiplexIFLayer',
    'MultiplexIFLoaderPlugin',
]
