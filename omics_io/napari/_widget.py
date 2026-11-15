"""
npe2 Widget Contributions for MechScape.

Provides factory functions for the three registration dock panels:
  • make_tps_widget        — TPS Landmark Registration
  • make_contour_widget    — Contour ICP Registration
  • make_niche_labeling_widget — Niche Labeling

Each factory takes NO parameters and uses napari.current_viewer() to obtain
the active viewer.  This avoids relying on in_n_out dependency injection,
which is unreliable across npe2 versions.

_collect_configs_from_viewer() is the bridge between the reader and widgets:
it converts the ``_omics_layer`` / ``_omics_yaml_path`` metadata keys on
napari layers into the 'configs' list format that existing registration
plugins expect.
"""

import sys
from pathlib import Path
from typing import Any, Dict, List

import napari
from qtpy.QtWidgets import QLabel, QVBoxLayout, QWidget

# Display name mapping used when building configs
_DISPLAY_NAMES: Dict[str, str] = {
    "MechanomicsLayer": "AFM",
    "SpatialTranscriptomicsLayer": "Transcriptomics",
    "SpatialMetabolomicsLayer": "Metabolomics",
    "MultiplexIFLayer": "MultiplexIF",
}

# Project root — ensures util/ is importable regardless of working directory
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _ensure_util_on_path() -> None:
    """Add the project root to sys.path so util/ packages can be imported."""
    root_str = str(_PROJECT_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)


def _collect_configs_from_viewer(viewer) -> List[Dict[str, Any]]:
    """
    Build a registration 'configs' list from the layers currently open in the viewer.

    The reader hook stores a reference to each loaded SpatialOmicsLayer in
    ``layer.metadata['_omics_layer']``.  This function collects unique
    omics layers (de-duplicated by source YAML path) and formats them as
    the dicts expected by the registration plugin ``setup()`` / ``get_widget()``
    methods::

        [
            {
                'path': Path,              # source YAML path
                'data': SpatialOmicsLayer, # loaded layer object
                'type': str,               # e.g. 'MechanomicsLayer'
                'display_name': str,       # e.g. 'AFM'
            },
            ...
        ]

    Args:
        viewer: Current napari Viewer.

    Returns:
        List of config dicts.  Empty if no OmicsLayer-backed layers are loaded.
    """
    configs: List[Dict[str, Any]] = []
    seen_paths: set = set()

    for layer in viewer.layers:
        meta = getattr(layer, "metadata", None) or {}
        omics_layer = meta.get("_omics_layer")
        yaml_path_str = meta.get("_omics_yaml_path", "")

        if omics_layer is None or yaml_path_str in seen_paths:
            continue

        seen_paths.add(yaml_path_str)
        type_name = type(omics_layer).__name__

        configs.append({
            "path": Path(yaml_path_str),
            "data": omics_layer,
            "type": type_name,
            "display_name": _DISPLAY_NAMES.get(type_name, type_name),
        })

    return configs


def _error_widget(message: str) -> QWidget:
    """Return a minimal widget showing an error or status message."""
    widget = QWidget()
    layout = QVBoxLayout()
    label = QLabel(message)
    label.setWordWrap(True)
    layout.addWidget(label)
    widget.setLayout(layout)
    return widget


# ---------------------------------------------------------------------------
# npe2 widget factory functions
# ---------------------------------------------------------------------------

def make_layer_manager_widget() -> QWidget:
    """
    npe2 widget factory: OmicsLayer Manager.

    Hides napari's native layer list and moves this widget into the left
    panel in its place.

    Returns:
        QWidget showing the hierarchy of loaded OmicsLayer datasets.
    """
    try:
        from qtpy.QtCore import QTimer
        from omics_io.napari.layer_manager import OmicsLayerManagerWidget

        viewer = napari.current_viewer()
        widget = OmicsLayerManagerWidget(viewer)

        # npe2 docks the returned widget asynchronously; delay until it exists
        QTimer.singleShot(0, widget.take_over_layer_list)

        return widget

    except Exception as e:
        import traceback
        traceback.print_exc()
        return _error_widget(f"OmicsLayer Manager could not be loaded.\n\n{e}")


def make_contour_widget() -> QWidget:
    """
    npe2 widget factory: Contour ICP Registration.

    Returns:
        QWidget for the Contour ICP Registration panel.
    """
    _ensure_util_on_path()
    try:
        from util.registration_plugins.contour_plugin import ContourPlugin

        viewer = napari.current_viewer()
        configs = _collect_configs_from_viewer(viewer)
        plugin = ContourPlugin()
        return plugin.get_widget(viewer, configs)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return _error_widget(
            f"Contour ICP Registration could not be loaded.\n\n{e}\n\n"
            "Make sure OmicsLayer YAML files are open in the viewer first."
        )


def make_niche_labeling_widget() -> QWidget:
    """
    npe2 widget factory: Niche Labeling.

    Returns:
        QWidget for the Niche Labeling panel.
    """
    _ensure_util_on_path()
    try:
        from util.registration_plugins.niche_labeling_plugin import NicheLabelingPlugin

        viewer = napari.current_viewer()
        configs = _collect_configs_from_viewer(viewer)
        plugin = NicheLabelingPlugin()
        return plugin.get_widget(viewer, configs)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return _error_widget(
            f"Niche Labeling could not be loaded.\n\n{e}\n\n"
            "Make sure OmicsLayer YAML files are open in the viewer first."
        )


def make_project_widget() -> QWidget:
    """
    npe2 widget factory: MechScape Project.

    Returns:
        QWidget for the MechScape Project management panel.
    """
    try:
        from omics_io.napari.project_widget import ProjectWidget

        viewer = napari.current_viewer()
        return ProjectWidget(viewer)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return _error_widget(f"MechScape Project Widget could not be loaded.\n\n{e}")
