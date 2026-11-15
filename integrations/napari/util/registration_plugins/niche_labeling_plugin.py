"""
Niche Labeling Plugin

Interactive niche selection and labeling tool for spatial omics data.
Allows users to select niches, apply labels, and save to YAML files.
"""

import sys
from pathlib import Path
from typing import List, Dict, Set, Tuple, Any, TYPE_CHECKING, Optional
import numpy as np
from qtpy.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel,
    QPushButton, QLineEdit, QListWidget, QListWidgetItem,
    QCheckBox, QGridLayout, QMessageBox
)
from qtpy.QtCore import Qt
from qtpy.QtGui import QColor, QPixmap, QIcon

if TYPE_CHECKING:
    import napari

# Add parent directories to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from omics_io.plugins import RegistrationMethodPlugin
from omics_io import get_omics_registry

# Import label configuration
from .label_config import LabelPresets


class NicheLabelingPlugin(RegistrationMethodPlugin):
    """
    Plugin for interactive niche selection and labeling.

    Provides UI for selecting niches in napari viewer, applying labels,
    and persisting labels to YAML files.
    """

    def __init__(self):
        """Initialize the niche labeling plugin."""
        super().__init__()

        # State management
        self.selected_niches: Set[str] = set()
        self.niche_labels: Dict[str, str] = {}
        self.label_colors: Dict[str, str] = {}
        self.dirty: bool = False
        self.color_by_label_enabled: bool = True

        # Data structures
        self.omics_configs: List[Dict] = []
        self.niche_index: Dict[str, Tuple[str, Any, int]] = {}
        self.layer_niche_ids: Dict[str, List[str]] = {}
        self.yaml_paths: Dict[str, str] = {}
        self.omics_layers: Dict[str, Any] = {}
        self._niches_by_omics_type: Dict[str, List[str]] = {}  # Temporary mapping before layer connection

        # UI components
        self.viewer: Optional['napari.Viewer'] = None
        self.widget: Optional[QWidget] = None
        self.selection_label: Optional[QLabel] = None
        self.label_input: Optional[QLineEdit] = None
        self.label_list: Optional[QListWidget] = None
        self.color_by_label_checkbox: Optional[QCheckBox] = None
        self.save_button: Optional[QPushButton] = None
        self.status_label: Optional[QLabel] = None

    @property
    def method_id(self) -> str:
        return "niche_labeling"

    @property
    def display_name(self) -> str:
        return "Niche Labeling"

    @property
    def description(self) -> str:
        return "Interactive niche selection and labeling tool"

    def can_register(self, source_type: str, target_type: str) -> bool:
        """
        Niche labeling works with any spatial omics types.

        Args:
            source_type: Source omics type
            target_type: Target omics type

        Returns:
            True (works with all spatial omics)
        """
        return True

    def get_widget(self, viewer: 'napari.Viewer', configs: List[Dict]) -> QWidget:
        """
        Initialize the plugin and return the QWidget without docking it.

        Used by the npe2 widget contribution factory so napari manages the
        dock lifecycle.  ``setup()`` delegates here and then docks the widget.

        Args:
            viewer:  Napari viewer instance.
            configs: List of omics configuration dictionaries.

        Returns:
            The fully initialised Niche Labeling QWidget.
        """
        self.viewer = viewer
        self.omics_configs = configs

        self._build_niche_index()
        self._load_existing_labels()
        self._create_ui()        # builds self.widget without docking it
        self._setup_interaction()

        print("✓ Niche Labeling plugin initialized")
        return self.widget

    def setup(self, viewer: 'napari.Viewer', configs: List[Dict]) -> None:
        """
        Setup niche labeling UI and add it to the viewer dock.

        Retained for backward compatibility with the standalone viewer
        (multi_omics_viewer_v2.py).  Delegates to ``get_widget()`` then
        docks the result.

        Args:
            viewer: Napari viewer instance
            configs: List of omics configuration dictionaries
        """
        widget = self.get_widget(viewer, configs)
        viewer.window.add_dock_widget(widget, name="Niche Labeling", area='right')

    def _build_niche_index(self):
        """Build index of all niches from configs"""
        # First pass: index all niches by omics_type
        niches_by_omics_type = {}  # omics_type -> list of (niche_id, niche, idx)

        for config in self.omics_configs:
            # Extract info from config dict
            # Config structure: {'path': Path, 'data': OmicsLayer, 'type': str, 'display_name': str}
            yaml_path = config.get('path')
            omics_layer = config.get('data')
            omics_type = config.get('type')  # e.g., 'MechanomicsLayer'

            if omics_layer is None or omics_type is None:
                continue

            try:
                # Store omics layer and yaml path
                self.omics_layers[omics_type] = omics_layer
                if yaml_path:
                    self.yaml_paths[omics_type] = str(yaml_path)

                # Index niches
                if hasattr(omics_layer, 'niches'):
                    niches_by_omics_type[omics_type] = []

                    for idx, niche in enumerate(omics_layer.niches):
                        niche_id = f"{omics_type}_{niche.id}"
                        self.niche_index[niche_id] = (omics_type, niche, idx)
                        niches_by_omics_type[omics_type].append(niche_id)

            except Exception as e:
                print(f"Warning: Could not index niches for {omics_type}: {e}")
                import traceback
                traceback.print_exc()
                continue

        # Store temporarily - will be mapped to actual layer names in _setup_interaction
        self._niches_by_omics_type = niches_by_omics_type
        print(f"\nIndexed niches from {len(niches_by_omics_type)} omics type(s):")

    def _load_existing_labels(self):
        """Load any existing labels from Niche objects"""
        for niche_id, (omics_type, niche_obj, _) in self.niche_index.items():
            label = niche_obj.metadata.get('label', 'unknown')
            self.niche_labels[niche_id] = label

            # Assign color if not "unknown"
            if label.lower() != 'unknown' and label not in self.label_colors:
                self.label_colors[label] = LabelPresets.get_color_for_label(
                    label, self.label_colors
                )

    def _create_ui(self):
        """Create the dock widget UI"""
        self.widget = QWidget()
        layout = QVBoxLayout()

        # Instructions
        instructions = QGroupBox("Instructions")
        inst_layout = QVBoxLayout()
        inst_label = QLabel(
            "1. Switch to SELECT mode (S key) in napari\n"
            "2. Click niches/spots to select them\n"
            "3. Apply labels using presets or custom input\n"
            "4. Save to persist labels to YAML files\n\n"
            "Supports: Mechanomics, Metabolomics, Transcriptomics"
        )
        inst_label.setWordWrap(True)
        inst_layout.addWidget(inst_label)
        instructions.setLayout(inst_layout)
        layout.addWidget(instructions)

        # Selection display
        selection_group = QGroupBox("Selection")
        selection_layout = QVBoxLayout()
        self.selection_label = QLabel("0 niches selected")
        selection_layout.addWidget(self.selection_label)

        # Refresh button for debugging
        refresh_btn = QPushButton("Refresh Selection")
        refresh_btn.clicked.connect(self._refresh_selection_from_napari)
        refresh_btn.setToolTip("Manually update selection from napari (for debugging)")
        selection_layout.addWidget(refresh_btn)

        clear_btn = QPushButton("Clear Selection")
        clear_btn.clicked.connect(self.clear_selection)
        selection_layout.addWidget(clear_btn)
        selection_group.setLayout(selection_layout)
        layout.addWidget(selection_group)

        # Label input
        label_input_group = QGroupBox("Custom Label")
        label_input_layout = QHBoxLayout()
        self.label_input = QLineEdit()
        self.label_input.setPlaceholderText("Enter label name...")
        self.label_input.returnPressed.connect(self._apply_custom_label)
        label_input_layout.addWidget(self.label_input)
        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(self._apply_custom_label)
        label_input_layout.addWidget(apply_btn)
        label_input_group.setLayout(label_input_layout)
        layout.addWidget(label_input_group)

        # Quick labels
        quick_labels_group = QGroupBox("Quick Labels")
        quick_labels_layout = QGridLayout()

        # Get presets for loaded omics types
        omics_types = list(self.omics_layers.keys())
        presets = LabelPresets.get_all_presets(omics_types)

        row, col = 0, 0
        max_cols = 2
        for preset in presets:
            btn = QPushButton(preset)
            btn.clicked.connect(lambda checked, p=preset: self.apply_label(p))
            quick_labels_layout.addWidget(btn, row, col)
            col += 1
            if col >= max_cols:
                col = 0
                row += 1

        quick_labels_group.setLayout(quick_labels_layout)
        layout.addWidget(quick_labels_group)

        # Label legend
        legend_group = QGroupBox("Label Legend")
        legend_layout = QVBoxLayout()
        self.label_list = QListWidget()
        self.label_list.itemClicked.connect(self._on_label_list_clicked)
        legend_layout.addWidget(self.label_list)
        legend_group.setLayout(legend_layout)
        layout.addWidget(legend_group)

        # Batch operations
        batch_group = QGroupBox("Batch Operations")
        batch_layout = QVBoxLayout()

        select_unlabeled_btn = QPushButton("Select All Unlabeled")
        select_unlabeled_btn.clicked.connect(self.select_all_unlabeled)
        batch_layout.addWidget(select_unlabeled_btn)

        reset_btn = QPushButton("Reset Selected to Unknown")
        reset_btn.clicked.connect(lambda: self.apply_label("unknown"))
        batch_layout.addWidget(reset_btn)

        self.color_by_label_checkbox = QCheckBox("Color by Label")
        self.color_by_label_checkbox.setChecked(True)
        self.color_by_label_checkbox.stateChanged.connect(self._toggle_color_by_label)
        batch_layout.addWidget(self.color_by_label_checkbox)

        batch_group.setLayout(batch_layout)
        layout.addWidget(batch_group)

        # Save/Load
        save_group = QGroupBox("Save")
        save_layout = QVBoxLayout()

        self.save_button = QPushButton("Save Labels to YAML")
        self.save_button.clicked.connect(self.save_labels_to_yaml)
        save_layout.addWidget(self.save_button)

        self.status_label = QLabel("No changes")
        self.status_label.setStyleSheet("color: gray;")
        save_layout.addWidget(self.status_label)

        save_group.setLayout(save_layout)
        layout.addWidget(save_group)

        # Finalize
        layout.addStretch()
        self.widget.setLayout(layout)

        # Initialize displays
        self.update_label_legend()
        self.update_save_indicator()

    def _setup_interaction(self):
        """Setup interaction using napari's built-in selection"""
        print("\nSetting up niche selection interaction...")

        # Map actual napari layer names to omics types
        # Layer name patterns:
        # - "AFM Niches" -> MechanomicsLayer
        # - "Metabolomics Spots" -> SpatialMetabolomicsLayer
        # - "Transcriptomics Spots" -> SpatialTranscriptomicsLayer

        omics_type_keywords = {
            'MechanomicsLayer': ['afm', 'mechanomics'],
            'SpatialMetabolomicsLayer': ['metabolomics', 'maldi'],
            'SpatialTranscriptomicsLayer': ['transcriptomics', 'spatial transcriptomics', 'visium'],
        }

        # Find points layers for niches/spots and map to omics types
        for layer in self.viewer.layers:
            # Check if it's a Points layer using type name
            layer_type_name = type(layer).__name__
            layer_name_lower = layer.name.lower()

            # Match layers with 'niche' or 'spot' in the name (for different omics types)
            is_spatial_points = (layer_type_name == 'Points' and
                                ('niche' in layer_name_lower or 'spot' in layer_name_lower))

            if is_spatial_points:
                # Try to match this layer to an omics type
                matched_omics_type = None
                for omics_type, keywords in omics_type_keywords.items():
                    if any(keyword in layer_name_lower for keyword in keywords):
                        matched_omics_type = omics_type
                        break

                # If matched, create the mapping
                if matched_omics_type and matched_omics_type in self._niches_by_omics_type:
                    self.layer_niche_ids[layer.name] = self._niches_by_omics_type[matched_omics_type]
                    print(f"  ✓ Mapped layer '{layer.name}' -> {matched_omics_type} ({len(self.layer_niche_ids[layer.name])} niches)")

                    # Use functools.partial to avoid closure issues with lambda
                    from functools import partial
                    callback = partial(self._on_selection_changed, layer.name)
                    # Connect to 'highlight' event - this fires when selection changes
                    # 'selected_data' is a property, not an event
                    layer.events.highlight.connect(callback)
                else:
                    print(f"  ⚠ Could not match layer '{layer.name}' to any omics type")

        print(f"\nConnected to {len(self.layer_niche_ids)} layer(s)")

    def _on_selection_changed(self, layer_name: str, event=None):
        """Handle selection changes from napari's built-in selection tools"""
        print(f"\n[Selection Changed] Layer: {layer_name}")

        # Get the layer
        layer = None
        for l in self.viewer.layers:
            if l.name == layer_name:
                layer = l
                break

        if layer is None:
            print(f"  ERROR: Layer '{layer_name}' not found in viewer")
            return

        if layer_name not in self.layer_niche_ids:
            print(f"  ERROR: Layer '{layer_name}' not in indexed layers")
            print(f"  Available layers: {list(self.layer_niche_ids.keys())}")
            return

        # Get selected indices from napari
        selected_indices = layer.selected_data
        print(f"  Napari selected indices: {selected_indices}")

        # Map indices to niche IDs
        niche_ids = self.layer_niche_ids[layer_name]
        print(f"  Total niches in layer: {len(niche_ids)}")

        # Update our selection set
        # Clear previous selection from this layer
        layer_niches = set(niche_ids)
        self.selected_niches = self.selected_niches - layer_niches

        # Add newly selected niches
        for idx in selected_indices:
            if idx < len(niche_ids):
                self.selected_niches.add(niche_ids[idx])

        print(f"  Plugin now has {len(self.selected_niches)} niches selected")

        # Update UI (but don't update visual feedback - napari handles selection highlighting)
        self.update_selection_display()

    def apply_label(self, label: str):
        """Apply label to selected niches"""
        if not self.selected_niches:
            QMessageBox.warning(
                self.widget, "No Selection",
                "Please select niches first."
            )
            return

        # Validate label
        label = label.strip()
        if not label or len(label) > 50:
            QMessageBox.warning(
                self.widget, "Invalid Label",
                "Label must be between 1 and 50 characters."
            )
            return

        # Apply to all selected niches
        for niche_id in self.selected_niches:
            self.niche_labels[niche_id] = label

            # Update underlying Niche object
            omics_type, niche_obj, layer_idx = self.niche_index[niche_id]
            niche_obj.metadata['label'] = label

        # Assign color if new label
        if label.lower() != 'unknown' and label not in self.label_colors:
            self.label_colors[label] = LabelPresets.get_color_for_label(
                label, self.label_colors
            )

        # Mark as dirty
        self.dirty = True

        # Update UI
        self.update_visual_feedback()
        self.update_label_legend()
        self.update_save_indicator()

        # Clear input
        if self.label_input:
            self.label_input.clear()

    def _apply_custom_label(self):
        """Apply label from text input"""
        label = self.label_input.text().strip()
        if label:
            self.apply_label(label)

    def update_visual_feedback(self):
        """Update niche colors and sizes based on selection and labels"""
        try:
            for layer in self.viewer.layers:
                layer_type_name = type(layer).__name__
                if layer_type_name == 'Points' and layer.name in self.layer_niche_ids:
                    self._update_layer_visual(layer)
        except Exception as e:
            print(f"Error in update_visual_feedback: {e}")
            import traceback
            traceback.print_exc()

    def _update_layer_visual(self, layer):
        """Update visual properties of a single layer"""
        layer_name = layer.name
        if layer_name not in self.layer_niche_ids:
            return

        niche_ids = self.layer_niche_ids[layer_name]

        if len(niche_ids) == 0:
            return

        # Build color array
        face_colors = []

        for niche_id in niche_ids:
            label = self.niche_labels.get(niche_id, 'unknown')

            # Determine colors based on label
            if self.color_by_label_enabled:
                if label.lower() == 'unknown':
                    face_color = LabelPresets.UNKNOWN_COLOR
                else:
                    face_color = self.label_colors.get(label, LabelPresets.UNKNOWN_COLOR)
            else:
                face_color = '#00FFFF'  # Default cyan

            face_colors.append(face_color)

        # Update layer face colors
        # Use numpy array to avoid ambiguous truth value errors
        try:
            layer.face_color = np.array(face_colors)
        except Exception as e:
            print(f"Error updating layer colors: {e}")
            # Fallback: set single color for whole layer
            layer.face_color = '#00FFFF'

    def update_label_legend(self):
        """Update the label legend list"""
        if not self.label_list:
            return

        # Count labels
        label_counts = {}
        for label in self.niche_labels.values():
            label_counts[label] = label_counts.get(label, 0) + 1

        # Clear and rebuild
        self.label_list.clear()

        # Sort labels (unknown last)
        sorted_labels = sorted(label_counts.keys())
        if 'unknown' in sorted_labels:
            sorted_labels.remove('unknown')
            sorted_labels.append('unknown')

        for label in sorted_labels:
            count = label_counts[label]

            # Create colored icon
            color = self.label_colors.get(label, LabelPresets.UNKNOWN_COLOR)
            pixmap = QPixmap(16, 16)
            pixmap.fill(QColor(color))
            icon = QIcon(pixmap)

            # Create item
            item = QListWidgetItem(icon, f"{label} ({count})")
            item.setData(Qt.UserRole, label)
            self.label_list.addItem(item)

    def _on_label_list_clicked(self, item):
        """Handle click on label legend item"""
        label = item.data(Qt.UserRole)
        self.select_all_with_label(label)

    def select_all_with_label(self, label: str):
        """Select all niches with given label"""
        self.selected_niches = {
            niche_id for niche_id, lbl in self.niche_labels.items()
            if lbl == label
        }
        self._sync_selection_to_napari()
        self.update_visual_feedback()
        self.update_selection_display()

    def select_all_unlabeled(self):
        """Select all niches with 'unknown' label"""
        self.selected_niches = {
            niche_id for niche_id, label in self.niche_labels.items()
            if label.lower() == 'unknown'
        }
        self._sync_selection_to_napari()
        self.update_visual_feedback()
        self.update_selection_display()

    def clear_selection(self):
        """Clear all selected niches"""
        self.selected_niches.clear()
        self._sync_selection_to_napari()
        self.update_visual_feedback()
        self.update_selection_display()

    def _refresh_selection_from_napari(self):
        """Manually refresh selection from napari layers (for debugging)"""
        print("\n[Manual Refresh] Reading selection from napari...")
        self.selected_niches.clear()

        for layer in self.viewer.layers:
            layer_type_name = type(layer).__name__
            if layer_type_name == 'Points' and layer.name in self.layer_niche_ids:
                selected_indices = layer.selected_data
                niche_ids = self.layer_niche_ids[layer.name]

                print(f"  Layer '{layer.name}': {len(selected_indices)} selected")

                for idx in selected_indices:
                    if idx < len(niche_ids):
                        self.selected_niches.add(niche_ids[idx])

        print(f"  Total selected: {len(self.selected_niches)} niches")
        self.update_selection_display()

    def _sync_selection_to_napari(self):
        """Sync our selection state to napari layers"""
        # For each layer, set the selected_data based on our selected_niches
        for layer in self.viewer.layers:
            layer_type_name = type(layer).__name__
            if layer_type_name == 'Points' and layer.name in self.layer_niche_ids:
                niche_ids = self.layer_niche_ids[layer.name]

                # Find indices of selected niches in this layer
                selected_indices = set()
                for idx, niche_id in enumerate(niche_ids):
                    if niche_id in self.selected_niches:
                        selected_indices.add(idx)

                # Update napari's selection
                layer.selected_data = selected_indices

    def update_selection_display(self):
        """Update the selection count label"""
        if self.selection_label:
            count = len(self.selected_niches)
            self.selection_label.setText(f"{count} niche{'s' if count != 1 else ''} selected")

    def _toggle_color_by_label(self, state):
        """Toggle color by label mode"""
        self.color_by_label_enabled = bool(state)
        self.update_visual_feedback()

    def update_save_indicator(self):
        """Update the save status indicator"""
        if self.dirty:
            self.status_label.setText("⚠ Unsaved changes")
            self.status_label.setStyleSheet("color: orange;")
            if self.save_button:
                self.save_button.setStyleSheet("font-weight: bold;")
        else:
            self.status_label.setText("✓ All changes saved")
            self.status_label.setStyleSheet("color: green;")
            if self.save_button:
                self.save_button.setStyleSheet("")

    def save_labels_to_yaml(self):
        """Save all labeled niches back to YAML files"""
        try:
            # Group niches by omics type
            yaml_updates = {}

            for niche_id, label in self.niche_labels.items():
                omics_type, niche_obj, _ = self.niche_index[niche_id]

                if omics_type not in yaml_updates:
                    yaml_updates[omics_type] = []

                # Ensure metadata is updated
                niche_obj.metadata['label'] = label
                yaml_updates[omics_type].append(niche_obj)

            # Save each YAML file
            saved_count = 0
            for omics_type in yaml_updates.keys():
                if self._save_yaml_file(omics_type):
                    saved_count += 1

            # Clear dirty flag
            self.dirty = False
            self.update_save_indicator()

            # Show success message
            QMessageBox.information(
                self.widget, "Save Successful",
                f"Saved labels to {saved_count} file(s)."
            )

        except Exception as e:
            QMessageBox.critical(
                self.widget, "Save Failed",
                f"Failed to save labels:\n{str(e)}"
            )

    def _save_yaml_file(self, omics_type: str) -> bool:
        """Save YAML file for a specific omics type"""
        try:
            # Get the omics layer and yaml path
            omics_layer = self.omics_layers.get(omics_type)
            yaml_path = self.yaml_paths.get(omics_type)

            if omics_layer is None:
                print(f"Warning: No omics layer found for {omics_type}")
                return False

            if yaml_path is None:
                print(f"Warning: No YAML path found for {omics_type}")
                return False

            # Save using the omics layer's save method
            omics_layer.save_to_yaml(yaml_path)
            print(f"✓ Saved {omics_type} labels to {yaml_path}")
            return True

        except Exception as e:
            print(f"Error saving {omics_type}: {e}")
            import traceback
            traceback.print_exc()
            return False
