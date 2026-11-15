"""
TPS Registration Plugin

Wraps the existing TPSRegistration class as a RegistrationMethodPlugin
for integration with the omics_io architecture.
"""

from typing import List, Dict, TYPE_CHECKING
import sys
from pathlib import Path

if TYPE_CHECKING:
    import napari

# Add parent directory to path to import TPS_registration
sys.path.insert(0, str(Path(__file__).parent.parent))
from TPS_registration import TPSRegistration

# Import plugin base class
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from omics_io.plugins import RegistrationMethodPlugin


class TPSPlugin(RegistrationMethodPlugin):
    """
    Plugin wrapper for TPS (Thin Plate Spline) landmark-based registration.

    Provides BigWarp-style manual landmark registration between omics layers.
    """

    def __init__(self):
        """Initialize TPS plugin."""
        self.tps_registration = None

    @property
    def method_id(self) -> str:
        return "tps_landmark"

    @property
    def display_name(self) -> str:
        return "TPS Landmark Registration"

    @property
    def description(self) -> str:
        return "Manual landmark-based registration using Thin Plate Spline transformation"

    def can_register(self, source_type: str, target_type: str) -> bool:
        """
        TPS registration works between any spatial omics types.

        Args:
            source_type: Source omics type (e.g., 'MechanomicsLayer')
            target_type: Target omics type (e.g., 'SpatialTranscriptomicsLayer')

        Returns:
            True if registration is supported
        """
        # TPS works for any combination of spatial omics
        spatial_types = ['MechanomicsLayer', 'SpatialTranscriptomicsLayer',
                        'ProteomicsLayer', 'MetabolomicsLayer']
        return any(s in source_type for s in spatial_types) and \
               any(t in target_type for t in spatial_types)

    def get_widget(self, viewer: 'napari.Viewer', configs: List[Dict]):
        """
        Initialise TPS registration and return its QWidget without docking.

        Used by the npe2 widget contribution factory so napari manages the
        dock lifecycle.  ``setup()`` delegates here and then docks the result.

        Args:
            viewer:  Napari viewer instance.
            configs: List of omics configuration dictionaries.

        Returns:
            QWidget for the TPS Registration panel.
        """
        self.tps_registration = TPSRegistration(viewer, configs)
        widget = self.tps_registration.get_widget()
        print("✓ TPS Landmark Registration plugin initialized")
        return widget

    def setup(self, viewer: 'napari.Viewer', configs: List[Dict]) -> None:
        """
        Setup TPS registration UI and add it to the viewer dock.

        Retained for backward compatibility with the standalone viewer.

        Args:
            viewer: Napari viewer instance
            configs: List of omics configuration dictionaries
        """
        widget = self.get_widget(viewer, configs)
        viewer.window.add_dock_widget(widget, name="Registration", area='right')

    def get_transform(self):
        """
        Get the last computed transformation.

        Returns:
            Transform information dictionary or None
        """
        if self.tps_registration is not None:
            return self.tps_registration.last_transform
        return None

    def apply(self):
        """Apply registration using the plugin's registration method."""
        if self.tps_registration is not None:
            self.tps_registration.apply_registration()

    def reset(self):
        """Reset registration to initial state."""
        if self.tps_registration is not None:
            self.tps_registration.clear_landmarks()
