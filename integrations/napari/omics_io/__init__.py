"""
Omics IO - Unified Multi-Omics Data Management

Provides:
- Unified data model for all omics types
- Explicit coordinate system management
- Plugin architecture for extensibility
- Napari integration utilities

Architecture:
    omics_io/
    ├── base/              - Base classes (OmicsLayer, SpatialOmicsLayer)
    ├── coordinates/       - Coordinate system management
    ├── loaders/           - Omics-specific loader plugins
    ├── plugins/           - Plugin registry system
    └── napari/            - Napari integration utilities
"""

# Core data structures
from .base import (
    OmicsMetadata,
    Channel,
    Niche,
    OmicsLayer,
    ReferenceImage,
    SpatialOmicsLayer
)

# Coordinate system
from .coordinates import (
    CoordinateSpace,
    CoordinateTransform,
    CoordinateSystem,
    CoordinateFactory,
    create_simple_transform,
    create_identity_transform
)

# Plugin system
from .plugins import (
    OmicsLoaderPlugin,
    OmicsRegistry,
    get_omics_registry,
    RegistrationMethodPlugin,
    RegistrationRegistry,
    get_registration_registry
)

# Napari utilities
from .napari import LayerGroup

# Project system
from .project import (
    MechScapeProject,
    ProjectLayer,
    ProjectSample,
    StepStatus,
    WorkflowStep,
    WorkflowEngine,
    StepResult,
    CyclicDependencyError,
    ProjectExporter,
)

# Import loaders to trigger auto-registration
from . import loaders  # This triggers the registration

__version__ = "2.0.0"

__all__ = [
    # Data structures
    'OmicsMetadata',
    'Channel',
    'Niche',
    'OmicsLayer',
    'ReferenceImage',
    'SpatialOmicsLayer',

    # Coordinate system
    'CoordinateSpace',
    'CoordinateTransform',
    'CoordinateSystem',
    'CoordinateFactory',
    'create_simple_transform',
    'create_identity_transform',

    # Plugin system
    'OmicsLoaderPlugin',
    'OmicsRegistry',
    'get_omics_registry',
    'RegistrationMethodPlugin',
    'RegistrationRegistry',
    'get_registration_registry',

    # Napari
    'LayerGroup',

    # Project system
    'MechScapeProject',
    'ProjectLayer',
    'ProjectSample',
    'StepStatus',
    'WorkflowStep',
    'WorkflowEngine',
    'StepResult',
    'CyclicDependencyError',
    'ProjectExporter',
    'run_end_to_end',
]


def run_end_to_end(
    project_path,
    viewer=None,
    steps=None,
    output_dir=None,
    export_formats=("yaml", "csv"),
    interactive=False,
):
    """
    Load a MechScapeProject, run all pending workflow steps, and export results.

    Args:
        project_path:   Path to the .mechscape.yaml project file.
        viewer:         napari Viewer instance (required when interactive=True).
        steps:          List of step IDs to run; None runs all pending.
        output_dir:     Override the project's configured output directory.
        export_formats: Iterable of export format strings ("yaml", "csv", "json").
        interactive:    If True, dock plugin widgets into the viewer.

    Returns:
        Dict with keys "project", "steps" (StepResult dict), "exports", "status".
        status is "success", "partial", or "failed".
    """
    from pathlib import Path

    project = MechScapeProject.load(Path(project_path))
    project.load_all_layers()

    if output_dir is not None:
        project.output_dir = Path(output_dir)

    engine = WorkflowEngine(project, viewer=viewer, interactive=interactive)
    step_results = engine.run_all_pending(step_ids=list(steps) if steps else None)

    exporter = ProjectExporter(project)
    exports = exporter.export_all(formats=list(export_formats))

    all_statuses = [r.status for r in step_results.values()]
    if any(s == StepStatus.FAILED for s in all_statuses):
        status = "failed"
    elif all(s in (StepStatus.DONE, StepStatus.SKIPPED) for s in all_statuses):
        status = "success"
    else:
        status = "partial"

    project.save()
    return {
        "project": project,
        "steps": step_results,
        "exports": exports,
        "status": status,
    }


def print_info():
    """Print information about registered plugins"""
    print(f"\n{'='*60}")
    print(f"Omics IO v{__version__}")
    print(f"{'='*60}")

    # Print registered loaders
    registry = get_omics_registry()
    print("\nRegistered Omics Loaders:")
    for info in registry.get_loader_info().values():
        print(f"  • {info['display_name']} ({info['omics_type']})")
        print(f"    Versions: {', '.join(info['supported_versions'])}")

    # Print registered registration methods
    reg_registry = get_registration_registry()
    print("\nRegistered Registration Methods:")
    for info in reg_registry.get_method_info().values():
        print(f"  • {info['display_name']} ({info['method_id']})")
        print(f"    {info['description']}")

    print(f"{'='*60}\n")
