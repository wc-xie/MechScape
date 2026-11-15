"""
Contour Registration Plugin

Wraps the existing ContourRegistration class as a RegistrationMethodPlugin
for integration with the omics_io architecture.
"""

from typing import List, Dict, TYPE_CHECKING
import sys
from pathlib import Path

if TYPE_CHECKING:
    import napari

# Add parent directory to path to import contour_registration
sys.path.insert(0, str(Path(__file__).parent.parent))
from contour_registration import ContourRegistration

# Import plugin base class
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from omics_io.plugins import RegistrationMethodPlugin


class ContourPlugin(RegistrationMethodPlugin):
    """
    Plugin wrapper for automatic contour-based registration using ICP.

    Extracts contours from AFM image and ST spots, then aligns them
    using the Iterative Closest Point (ICP) algorithm.
    """

    def __init__(self):
        """Initialize Contour plugin."""
        self.contour_registration = None

    @property
    def method_id(self) -> str:
        return "contour_icp"

    @property
    def display_name(self) -> str:
        return "Contour ICP Registration"

    @property
    def description(self) -> str:
        return "Automatic registration by aligning extracted contours using ICP algorithm"

    def can_register(self, source_type: str, target_type: str) -> bool:
        """
        Contour-based ICP registration works with any pair of omics layers
        (Image or Points) — the user selects the fixed/moving layers in the UI.
        """
        return True

    def get_widget(self, viewer: 'napari.Viewer', configs: List[Dict]):
        """
        Initialise contour registration and return its QWidget without docking.

        Used by the npe2 widget contribution factory so napari manages the
        dock lifecycle.  ``setup()`` delegates here and then docks the result.

        Args:
            viewer:  Napari viewer instance.
            configs: List of omics configuration dictionaries.

        Returns:
            QWidget for the Contour ICP Registration panel.
        """
        self.contour_registration = ContourRegistration(viewer, configs)
        widget = self.contour_registration.get_widget()
        print("✓ Contour ICP Registration plugin initialized")
        return widget

    def setup(self, viewer: 'napari.Viewer', configs: List[Dict]) -> None:
        """
        Setup Contour registration UI and add it to the viewer dock.

        Retained for backward compatibility with the standalone viewer.

        Args:
            viewer: Napari viewer instance
            configs: List of omics configuration dictionaries
        """
        widget = self.get_widget(viewer, configs)
        viewer.window.add_dock_widget(widget, name="Contour Registration", area='right')

    def get_transform(self):
        """
        Get the last computed transformation.

        Returns:
            Transform information dictionary or None
        """
        if self.contour_registration is not None:
            return self.contour_registration.last_transform
        return None

    def apply(self):
        """Apply registration using the plugin's registration method."""
        if self.contour_registration is not None:
            print("Use the Contour Registration UI to:")
            print("  1. Select fixed and moving layers")
            print("  2. Extract Fixed Contour / Extract Moving Contour")
            print("  3. Align Contours (ICP)")
            print("  4. Apply Transform to Moving Layer")

    def reset(self):
        """Reset registration to initial state."""
        if self.contour_registration is not None:
            self.contour_registration._clear_contours()
