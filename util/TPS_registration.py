"""
TPS (Thin Plate Spline) Registration Module

Provides landmark-based registration for aligning multi-omics layers.
Supports BigWarp-style workflow with fixed and moving landmarks.
"""

import numpy as np
import yaml
from scipy.interpolate import Rbf
from qtpy.QtWidgets import (QPushButton, QVBoxLayout, QWidget, QLabel,
                             QHBoxLayout, QFileDialog, QMessageBox, QGroupBox)


class TPSRegistration:
    """Handles TPS-based landmark registration between omics layers."""

    def __init__(self, viewer, configs=None):
        """
        Initialize TPS registration handler.

        Args:
            viewer: Napari viewer instance
            configs: List of omics configuration dictionaries (optional)
        """
        self.viewer = viewer
        self.configs = configs or []
        self.fixed_landmarks = None
        self.moving_landmarks = None
        self.landmark_label = None
        self.last_transform = None
        self.original_afm_positions = None

    def get_widget(self):
        """
        Set up landmark layers and return the registration QWidget.

        Used by the npe2 widget contribution factory so napari manages the
        dock lifecycle.  ``setup()`` calls this and then docks the widget.

        Returns:
            QWidget for the TPS Registration panel.
        """
        self._setup_landmark_layers()
        return self._create_registration_widget()

    def setup(self):
        """Setup landmark layers, create the widget, and add it to the dock."""
        widget = self.get_widget()
        self.viewer.window.add_dock_widget(widget, name="Registration", area='right')

    def _setup_landmark_layers(self):
        """Setup landmark layers for BigWarp-style registration."""
        # Fixed landmarks (reference - e.g., ST)
        self.fixed_landmarks = self.viewer.add_points(
            name="Fixed Landmarks (ST)",
            face_color='lime',
            border_color='white',
            size=30
        )

        # Moving landmarks (to be transformed - e.g., AFM)
        self.moving_landmarks = self.viewer.add_points(
            name="Moving Landmarks (AFM)",
            face_color='magenta',
            border_color='white',
            size=30
        )

        return self.fixed_landmarks, self.moving_landmarks

    def _create_registration_widget(self):
        """
        Build and return the TPS registration control QWidget.

        Creates the full panel UI and connects landmark-count events.
        Does NOT add the widget to the viewer dock.

        Returns:
            QWidget containing all registration controls.
        """
        widget = QWidget()
        layout = QVBoxLayout()

        # Instructions
        instructions_group = QGroupBox("Landmark Registration (BigWarp-style)")
        instructions_layout = QVBoxLayout()

        instructions = QLabel(
            "1. Select 'Fixed Landmarks (ST)' layer\n"
            "2. Click to place points on Transcriptomics reference\n"
            "3. Select 'Moving Landmarks (AFM)' layer\n"
            "4. Click corresponding points on AFM image/niches\n"
            "5. Repeat for 3+ pairs (more = better)\n"
            "6. Click 'Apply Registration' to transform AFM"
        )
        instructions.setWordWrap(True)
        instructions_layout.addWidget(instructions)
        instructions_group.setLayout(instructions_layout)
        layout.addWidget(instructions_group)

        # Landmark count display
        self.landmark_label = QLabel("Landmarks: 0 pairs")
        layout.addWidget(self.landmark_label)

        # Registration buttons
        reg_buttons = QHBoxLayout()

        apply_btn = QPushButton("Apply Registration")
        apply_btn.clicked.connect(self.apply_registration)
        reg_buttons.addWidget(apply_btn)

        clear_btn = QPushButton("Clear Landmarks")
        clear_btn.clicked.connect(self.clear_landmarks)
        reg_buttons.addWidget(clear_btn)

        layout.addLayout(reg_buttons)

        # File operations
        file_buttons = QHBoxLayout()

        save_btn = QPushButton("Save Landmarks")
        save_btn.clicked.connect(self.save_landmarks)
        file_buttons.addWidget(save_btn)

        load_btn = QPushButton("Load Landmarks")
        load_btn.clicked.connect(self.load_landmarks)
        file_buttons.addWidget(load_btn)

        layout.addLayout(file_buttons)

        # Save transformation
        save_transform_btn = QPushButton("Save Transformation to YAML")
        save_transform_btn.clicked.connect(self.save_transformation_to_yaml)
        layout.addWidget(save_transform_btn)

        widget.setLayout(layout)

        # Connect events to update landmark count
        self.fixed_landmarks.events.data.connect(self._update_landmark_count)
        self.moving_landmarks.events.data.connect(self._update_landmark_count)

        return widget

    def _update_landmark_count(self, _=None):
        """Update landmark count display."""
        n_fixed = len(self.fixed_landmarks.data)
        n_moving = len(self.moving_landmarks.data)
        n_pairs = min(n_fixed, n_moving)
        self.landmark_label.setText(f"Landmarks: {n_pairs} pairs (Fixed: {n_fixed}, Moving: {n_moving})")

    @staticmethod
    def get_world_coordinates(layer):
        """
        Get point positions in world coordinates (after affine transform).

        This applies the layer's current affine transformation to convert
        raw data coordinates to the actual world positions the user sees.

        Args:
            layer: Napari points layer

        Returns:
            np.ndarray: Transformed coordinates in world space
        """
        data = layer.data
        if len(data) == 0:
            return data

        affine_matrix = np.array(layer.affine.affine_matrix)

        # Apply affine transformation using homogeneous coordinates
        ones = np.ones((len(data), 1))
        homogeneous = np.hstack([data, ones])
        transformed = (affine_matrix @ homogeneous.T).T

        return transformed[:, :2]

    @staticmethod
    def compute_tps_transform(fixed_points, moving_points, target_points):
        """
        Compute Thin Plate Spline transformation.

        Args:
            fixed_points: Reference landmark positions (N x 2)
            moving_points: Moving landmark positions (N x 2)
            target_points: Points to transform (M x 2)

        Returns:
            np.ndarray: Transformed points (M x 2)
        """
        if len(fixed_points) < 3 or len(moving_points) < 3:
            return target_points

        # Use Radial Basis Function (similar to TPS)
        rbf_x = Rbf(moving_points[:, 0], moving_points[:, 1], fixed_points[:, 0],
                    function='thin_plate', smooth=0)
        rbf_y = Rbf(moving_points[:, 0], moving_points[:, 1], fixed_points[:, 1],
                    function='thin_plate', smooth=0)

        # Transform target points
        transformed_x = rbf_x(target_points[:, 0], target_points[:, 1])
        transformed_y = rbf_y(target_points[:, 0], target_points[:, 1])

        return np.column_stack([transformed_x, transformed_y])

    def apply_registration(self):
        """Apply TPS transformation based on landmarks."""
        fixed_data = self.fixed_landmarks.data
        moving_data = self.moving_landmarks.data

        n_pairs = min(len(fixed_data), len(moving_data))

        if n_pairs < 3:
            QMessageBox.warning(None, "Insufficient Landmarks",
                              f"Need at least 3 landmark pairs. Currently have {n_pairs}.")
            return

        # Get matching pairs
        fixed_points = fixed_data[:n_pairs]
        moving_points = moving_data[:n_pairs]

        # Find AFM layers (both image and niches)
        afm_image_layer = None
        afm_niches_layer = None

        for layer in self.viewer.layers:
            if 'AFM Reference' in layer.name:
                afm_image_layer = layer
            elif 'AFM Niches' in layer.name and hasattr(layer, 'data'):
                afm_niches_layer = layer

        if afm_image_layer is None and afm_niches_layer is None:
            QMessageBox.warning(None, "No Layer Found", "AFM layers not found.")
            return

        try:
            # Transform AFM niches if present
            if afm_niches_layer is not None:
                # Store original raw positions
                self.original_afm_positions = afm_niches_layer.data.copy()

                # Get world coordinates (apply current affine from manual transforms)
                # This ensures TPS uses the visually-adjusted positions, not raw data
                world_positions = self.get_world_coordinates(afm_niches_layer)
                print(f"  ℹ Applied manual affine transform to {len(world_positions)} AFM niches before TPS")

                # Transform AFM niches using TPS
                transformed_positions = self.compute_tps_transform(
                    fixed_points, moving_points, world_positions
                )

                # Update layer with transformed positions
                afm_niches_layer.data = transformed_positions

                # Reset affine to identity since positions now incorporate the manual transform
                afm_niches_layer.affine = np.eye(3)
                print(f"  ✓ Transformed {len(transformed_positions)} AFM niches (affine reset to identity)")

            # Transform AFM image if present
            if afm_image_layer is not None:
                # For the image, we need to account for manual affine transforms
                # Note: Full image warping would require resampling; here we use average translation

                # Get current transformation components
                current_affine = np.array(afm_image_layer.affine.affine_matrix)
                current_translate = np.array(afm_image_layer.translate)

                # Extract translation from manual affine (the [0:2, 2] part of 3x3 matrix)
                manual_affine_translate = current_affine[:2, 2]

                # Calculate TPS-derived translation from landmarks
                translation_vectors = fixed_points - moving_points
                avg_translation = np.mean(translation_vectors, axis=0)

                # Combine: original translate + manual affine translate + TPS translation
                new_translate = [
                    current_translate[0] + manual_affine_translate[0] + avg_translation[0],
                    current_translate[1] + manual_affine_translate[1] + avg_translation[1]
                ]
                afm_image_layer.translate = new_translate

                # Reset affine to identity (keep only scale) since translation is now baked into translate
                afm_image_layer.affine = np.eye(3)

                print(f"  ℹ AFM image: manual affine translate={manual_affine_translate}, TPS translate={avg_translation}")
                print(f"  ✓ Applied combined translation to AFM image (affine reset to identity)")

            # Store transformation info
            self.last_transform = {
                'fixed_points': fixed_points,
                'moving_points': moving_points,
                'n_pairs': n_pairs,
                'transformed_layer': 'AFM'
            }

            QMessageBox.information(None, "Registration Complete",
                                  f"Successfully transformed AFM layers using {n_pairs} landmark pairs.\n"
                                  "Use 'Save Transformation to YAML' to persist changes.")

            print(f"✓ Registration applied with {n_pairs} landmark pairs")

        except Exception as e:
            QMessageBox.critical(None, "Registration Error", f"Failed to apply registration:\n{str(e)}")
            print(f"✗ Registration error: {e}")

    def clear_landmarks(self):
        """Clear all landmarks."""
        self.fixed_landmarks.data = np.empty((0, 2))
        self.moving_landmarks.data = np.empty((0, 2))
        self._update_landmark_count()
        print("✓ Landmarks cleared")

    def save_landmarks(self):
        """Save landmarks to CSV file."""
        fixed_data = self.fixed_landmarks.data
        moving_data = self.moving_landmarks.data
        n_pairs = min(len(fixed_data), len(moving_data))

        if n_pairs == 0:
            QMessageBox.warning(None, "No Landmarks", "No landmark pairs to save.")
            return

        filename, _ = QFileDialog.getSaveFileName(
            None, "Save Landmarks", "", "CSV Files (*.csv)"
        )

        if filename:
            try:
                fixed_points = fixed_data[:n_pairs]
                moving_points = moving_data[:n_pairs]

                # Save to CSV
                with open(filename, 'w') as f:
                    f.write("fixed_x,fixed_y,moving_x,moving_y\n")
                    for fp, mp in zip(fixed_points, moving_points):
                        f.write(f"{fp[0]},{fp[1]},{mp[0]},{mp[1]}\n")

                QMessageBox.information(None, "Success", f"Saved {n_pairs} landmark pairs to:\n{filename}")
                print(f"✓ Saved {n_pairs} landmarks to {filename}")

            except Exception as e:
                QMessageBox.critical(None, "Error", f"Failed to save landmarks:\n{str(e)}")

    def load_landmarks(self):
        """Load landmarks from CSV file."""
        filename, _ = QFileDialog.getOpenFileName(
            None, "Load Landmarks", "", "CSV Files (*.csv)"
        )

        if filename:
            try:
                # Load from CSV
                data = np.loadtxt(filename, delimiter=',', skiprows=1)

                if data.ndim == 1:
                    data = data.reshape(1, -1)

                fixed_points = data[:, :2]
                moving_points = data[:, 2:4]

                self.fixed_landmarks.data = fixed_points
                self.moving_landmarks.data = moving_points

                QMessageBox.information(None, "Success", f"Loaded {len(fixed_points)} landmark pairs from:\n{filename}")
                print(f"✓ Loaded {len(fixed_points)} landmarks from {filename}")

            except Exception as e:
                QMessageBox.critical(None, "Error", f"Failed to load landmarks:\n{str(e)}")

    def save_transformation_to_yaml(self):
        """Save the transformation to the AFM YAML file."""
        if self.last_transform is None:
            QMessageBox.warning(None, "No Transformation",
                              "No transformation has been applied yet.\n"
                              "Please apply registration first.")
            return

        # Find AFM/Mechanomics config
        afm_config = None
        for config in self.configs:
            if config['type'] == 'Mechanomics':
                afm_config = config
                break

        if afm_config is None:
            QMessageBox.warning(None, "No Config", "No Mechanomics configuration found.")
            return

        filename, _ = QFileDialog.getSaveFileName(
            None, "Save Transformed YAML",
            str(afm_config['path']),
            "YAML Files (*.yaml *.yml)"
        )

        if filename:
            try:
                # Load current YAML
                with open(afm_config['path'], 'r', encoding='utf-8') as f:
                    yaml_data = yaml.safe_load(f)

                # Add registration metadata to Mechanomics section
                if 'Mechanomics' in yaml_data:
                    if 'reference_image' not in yaml_data['Mechanomics']:
                        yaml_data['Mechanomics']['reference_image'] = {}

                    yaml_data['Mechanomics']['reference_image']['registration'] = {
                        'method': 'tps_landmark',
                        'n_landmarks': int(self.last_transform['n_pairs']),
                        'fixed_landmarks': self.last_transform['fixed_points'].tolist(),
                        'moving_landmarks': self.last_transform['moving_points'].tolist(),
                        'reference': 'SpatialTranscriptomics',
                        'transformed_layer': 'AFM'
                    }

                # Save updated YAML
                with open(filename, 'w', encoding='utf-8') as f:
                    yaml.dump(yaml_data, f, default_flow_style=False, sort_keys=False)

                QMessageBox.information(None, "Success",
                                      f"Transformation saved to:\n{filename}\n\n"
                                      f"Landmark pairs: {self.last_transform['n_pairs']}\n"
                                      f"Reference: SpatialTranscriptomics")
                print(f"✓ Transformation saved to {filename}")

            except Exception as e:
                QMessageBox.critical(None, "Error", f"Failed to save transformation:\n{str(e)}")
