"""
AFM Microrheology Analysis Module
==================================

Provides a complete pipeline for analysing JPK force-map files from
AFM microrheology experiments including:

- Extend (elastic modulus via Hertz/Sneddon/flat-punch contact mechanics)
- Creep and stress relaxation (SLS, Maxwell, Kelvin-Voigt, power-law models)
- Frequency-dependent rheology (storage G' and loss G'' moduli)
- Retract adhesion analysis

Quick start::

    from mechscape._backends.afm_microrheology import ForceMapPipeline, PipelineConfig

    config = PipelineConfig(
        spring_constant=0.063,          # N/m — from thermal noise calibration
        deflection_sensitivity=18.4e-9, # m/V
        tip_geometry='sphere',
        tip_param=10e-6,                # tip radius in meters
        cp_method='gof',
        creep_model='sls_relax',
    )
    pipeline = ForceMapPipeline(config)
    results = pipeline.run(
        'omics_data/mechanomics/Standard_Samples/mi-1-L2/map-data-*.jpk-force-map',
        output_dir='output/',
    )

Available contact-point methods: 'threshold', 'rov', 'gof', 'cnn'
Available creep/relax models:    'sls', 'sls_relax', 'maxwell', 'kv', 'power_law'
Available tip geometries:        'sphere', 'cone', 'flat'
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .export import to_tsv
    from .io.jpk_loader import FileMetadata, ForceCurveData, JPKForceMapLoader, SegmentData
    from .models import MODEL_REGISTRY
    from .pipeline import ForceCurveResult, ForceMapPipeline, PipelineConfig

__version__ = '1.0.0'

__all__ = [
    # High-level API
    'ForceMapPipeline',
    'PipelineConfig',
    'ForceCurveResult',
    # I/O
    'JPKForceMapLoader',
    'ForceCurveData',
    'SegmentData',
    'FileMetadata',
    # Export
    'to_tsv',
    # Models registry
    'MODEL_REGISTRY',
]


_LAZY_IMPORTS = {
    "ForceMapPipeline": (".pipeline", "ForceMapPipeline"),
    "PipelineConfig": (".pipeline", "PipelineConfig"),
    "ForceCurveResult": (".pipeline", "ForceCurveResult"),
    "JPKForceMapLoader": (".io.jpk_loader", "JPKForceMapLoader"),
    "ForceCurveData": (".io.jpk_loader", "ForceCurveData"),
    "SegmentData": (".io.jpk_loader", "SegmentData"),
    "FileMetadata": (".io.jpk_loader", "FileMetadata"),
    "to_tsv": (".export", "to_tsv"),
    "MODEL_REGISTRY": (".models", "MODEL_REGISTRY"),
}


def __getattr__(name: str) -> Any:
    """Load fitting dependencies only when the high-level API needs them.

    Reading JPK metadata and force curves is used by the Explore server and
    must stay lightweight.  In particular, importing ``mechscape._backends.afm_microrheology.io``
    should not initialize SciPy through the fitting pipeline.
    """

    target = _LAZY_IMPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = target
    value = getattr(import_module(module_name, __name__), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
