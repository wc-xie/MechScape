"""
Contour-based Registration Module

Provides automatic registration by aligning contours extracted from any two
napari Image or Points layers:
  - Image layers  → edge detection / Otsu thresholding
  - Points layers → alpha shape (concave hull)

Uses ICP (Iterative Closest Point) algorithm for contour alignment.
"""

import numpy as np
from scipy.spatial import Delaunay
from scipy.ndimage import gaussian_filter
from skimage import filters, measure, morphology, feature
from sklearn.neighbors import NearestNeighbors
import yaml
from qtpy.QtWidgets import (QPushButton, QVBoxLayout, QWidget, QLabel,
                             QHBoxLayout, QFileDialog, QMessageBox, QGroupBox,
                             QSpinBox, QDoubleSpinBox, QComboBox)
from qtpy.QtCore import Qt


class ContourRegistration:
    """
    Contour-based ICP registration between any two napari Image or Points layers.

    The user selects a *fixed* (target) layer and a *moving* (source) layer.
    Contours are extracted automatically based on layer type, then aligned with ICP.
    The resulting transform is applied to the moving layer (and optionally to all
    other layers that share the same OmicsLayer YAML source).
    """

    def __init__(self, viewer, configs=None):
        self.viewer = viewer
        self.configs = configs or []

        # Contour data
        self.fixed_contour = None        # target contour (stays in place)
        self.moving_contour = None       # source contour (gets transformed)
        self.fixed_contour_layer = None  # visualization layer
        self.moving_contour_layer = None
        self.last_transform = None

        # UI widget references (populated in _create_registration_widget)
        self.fixed_combo = None
        self.moving_combo = None
        self.contour_status = None

        # Parameters
        self.alpha = 100.0          # alpha shape parameter
        self.edge_sigma = 2.0       # Gaussian sigma for edge detection
        self.edge_threshold = 0.1   # edge detection threshold
        self.icp_max_iterations = 100
        self.icp_tolerance = 1e-6

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def get_widget(self):
        """Return the contour registration QWidget without docking (for npe2)."""
        return self._create_registration_widget()

    def setup(self):
        """Build widget and dock it (for standalone viewer)."""
        widget = self.get_widget()
        self.viewer.window.add_dock_widget(widget, name="Contour Registration", area='right')

    # ------------------------------------------------------------------
    # Widget construction
    # ------------------------------------------------------------------

    def _create_registration_widget(self):
        """Build and return the contour registration QWidget."""
        widget = QWidget()
        layout = QVBoxLayout()

        # --- Title ---
        title_group = QGroupBox("Contour-based Registration (ICP)")
        title_layout = QVBoxLayout()
        instructions = QLabel(
            "Automatic registration by aligning extracted contours.\n"
            "• Image layers  → edge detection / Otsu threshold\n"
            "• Points layers → alpha shape boundary\n"
            "• ICP algorithm aligns moving → fixed"
        )
        instructions.setWordWrap(True)
        title_layout.addWidget(instructions)
        title_group.setLayout(title_layout)
        layout.addWidget(title_group)

        # --- Layer Selection ---
        select_group = QGroupBox("Layer Selection")
        select_layout = QVBoxLayout()

        fixed_row = QHBoxLayout()
        fixed_row.addWidget(QLabel("Fixed (target):"))
        self.fixed_combo = QComboBox()
        fixed_row.addWidget(self.fixed_combo)
        select_layout.addLayout(fixed_row)

        moving_row = QHBoxLayout()
        moving_row.addWidget(QLabel("Moving (source):"))
        self.moving_combo = QComboBox()
        moving_row.addWidget(self.moving_combo)
        select_layout.addLayout(moving_row)

        refresh_btn = QPushButton("Refresh Layer List")
        refresh_btn.clicked.connect(self._refresh_layer_list)
        select_layout.addWidget(refresh_btn)

        select_group.setLayout(select_layout)
        layout.addWidget(select_group)

        # --- Parameters ---
        params_group = QGroupBox("Parameters")
        params_layout = QVBoxLayout()

        alpha_row = QHBoxLayout()
        alpha_row.addWidget(QLabel("Alpha (points boundary):"))
        self.alpha_spin = QDoubleSpinBox()
        self.alpha_spin.setRange(10.0, 1000.0)
        self.alpha_spin.setValue(self.alpha)
        self.alpha_spin.setSingleStep(10.0)
        self.alpha_spin.valueChanged.connect(lambda v: setattr(self, 'alpha', v))
        alpha_row.addWidget(self.alpha_spin)
        params_layout.addLayout(alpha_row)

        sigma_row = QHBoxLayout()
        sigma_row.addWidget(QLabel("Edge sigma (image):"))
        self.sigma_spin = QDoubleSpinBox()
        self.sigma_spin.setRange(0.5, 10.0)
        self.sigma_spin.setValue(self.edge_sigma)
        self.sigma_spin.setSingleStep(0.5)
        self.sigma_spin.valueChanged.connect(lambda v: setattr(self, 'edge_sigma', v))
        sigma_row.addWidget(self.sigma_spin)
        params_layout.addLayout(sigma_row)

        threshold_row = QHBoxLayout()
        threshold_row.addWidget(QLabel("Edge threshold:"))
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.01, 1.0)
        self.threshold_spin.setValue(self.edge_threshold)
        self.threshold_spin.setSingleStep(0.05)
        self.threshold_spin.valueChanged.connect(lambda v: setattr(self, 'edge_threshold', v))
        threshold_row.addWidget(self.threshold_spin)
        params_layout.addLayout(threshold_row)

        icp_row = QHBoxLayout()
        icp_row.addWidget(QLabel("ICP iterations:"))
        self.icp_spin = QSpinBox()
        self.icp_spin.setRange(10, 500)
        self.icp_spin.setValue(self.icp_max_iterations)
        self.icp_spin.valueChanged.connect(lambda v: setattr(self, 'icp_max_iterations', v))
        icp_row.addWidget(self.icp_spin)
        params_layout.addLayout(icp_row)

        params_group.setLayout(params_layout)
        layout.addWidget(params_group)

        # --- 1. Extract Contours ---
        extract_group = QGroupBox("1. Extract Contours")
        extract_layout = QVBoxLayout()

        extract_fixed_btn = QPushButton("Extract Fixed Contour")
        extract_fixed_btn.clicked.connect(lambda: self._extract_contour('fixed'))
        extract_layout.addWidget(extract_fixed_btn)

        extract_moving_btn = QPushButton("Extract Moving Contour")
        extract_moving_btn.clicked.connect(lambda: self._extract_contour('moving'))
        extract_layout.addWidget(extract_moving_btn)

        self.contour_status = QLabel("Fixed: -   Moving: -")
        extract_layout.addWidget(self.contour_status)

        extract_group.setLayout(extract_layout)
        layout.addWidget(extract_group)

        # --- 2. Register ---
        reg_group = QGroupBox("2. Register")
        reg_layout = QVBoxLayout()

        align_btn = QPushButton("Align Contours (ICP)")
        align_btn.clicked.connect(self._align_contours)
        reg_layout.addWidget(align_btn)

        apply_btn = QPushButton("Apply Transform to Moving Layer")
        apply_btn.clicked.connect(self._apply_transform)
        reg_layout.addWidget(apply_btn)

        reg_group.setLayout(reg_layout)
        layout.addWidget(reg_group)

        # --- Utility ---
        util_row = QHBoxLayout()
        clear_btn = QPushButton("Clear Contours")
        clear_btn.clicked.connect(self._clear_contours)
        util_row.addWidget(clear_btn)

        save_btn = QPushButton("Save Transform")
        save_btn.clicked.connect(self._save_transformation)
        util_row.addWidget(save_btn)
        layout.addLayout(util_row)

        restore_btn = QPushButton("Restore Original Position")
        restore_btn.clicked.connect(self._restore_original_position)
        layout.addWidget(restore_btn)

        widget.setLayout(layout)

        # Populate layer list once the widget is built
        self._refresh_layer_list()

        return widget

    # ------------------------------------------------------------------
    # Layer list helpers
    # ------------------------------------------------------------------

    def _refresh_layer_list(self):
        """Populate combos with all Image and Points layers in the viewer."""
        import napari.layers as nl

        prev_fixed = self.fixed_combo.currentText()
        prev_moving = self.moving_combo.currentText()

        self.fixed_combo.clear()
        self.moving_combo.clear()

        for layer in self.viewer.layers:
            if isinstance(layer, (nl.Image, nl.Points)):
                self.fixed_combo.addItem(layer.name)
                self.moving_combo.addItem(layer.name)

        # Restore previous selections if still present
        fi = self.fixed_combo.findText(prev_fixed)
        if fi >= 0:
            self.fixed_combo.setCurrentIndex(fi)

        mi = self.moving_combo.findText(prev_moving)
        if mi >= 0:
            self.moving_combo.setCurrentIndex(mi)
        elif prev_moving == '' and self.moving_combo.count() >= 2:
            # Default: make moving the second item so fixed ≠ moving
            self.moving_combo.setCurrentIndex(1)

    def _get_layer(self, name: str):
        """Return the napari layer with the given name, or None."""
        for layer in self.viewer.layers:
            if layer.name == name:
                return layer
        return None

    def _associated_layers(self, primary_layer):
        """
        Return all layers (excluding primary_layer) that share the same
        _omics_yaml_path metadata value as primary_layer.
        """
        yaml_path = getattr(primary_layer, 'metadata', {}).get('_omics_yaml_path', '')
        if not yaml_path:
            return []
        return [
            lyr for lyr in self.viewer.layers
            if lyr is not primary_layer
            and getattr(lyr, 'metadata', {}).get('_omics_yaml_path', '') == yaml_path
        ]

    # ------------------------------------------------------------------
    # Contour extraction
    # ------------------------------------------------------------------

    def _extract_contour(self, which: str):
        """
        Extract contour from the selected fixed or moving layer.

        Dispatches to _extract_image_contour (Image) or _extract_points_contour
        (Points) based on layer type.
        """
        import napari.layers as nl

        if which == 'fixed':
            layer_name = self.fixed_combo.currentText()
            edge_color = 'cyan'
            display_name = 'Fixed Contour'
        else:
            layer_name = self.moving_combo.currentText()
            edge_color = 'red'
            display_name = 'Moving Contour'

        if not layer_name:
            QMessageBox.warning(None, "No Layer Selected",
                                f"Please select a {which} layer first.")
            return

        layer = self._get_layer(layer_name)
        if layer is None:
            QMessageBox.warning(None, "Layer Not Found",
                                f"Layer '{layer_name}' not found. Click Refresh.")
            return

        try:
            if isinstance(layer, nl.Image):
                contour = self._extract_image_contour(layer)
            elif isinstance(layer, nl.Points):
                contour = self._extract_points_contour(layer)
            else:
                QMessageBox.warning(
                    None, "Unsupported Layer Type",
                    f"Layer '{layer_name}' is {type(layer).__name__}.\n"
                    "Only Image and Points layers are supported.")
                return

            if contour is None:
                return  # error already shown inside extraction method

            # Remove old visualisation layer
            old_layer = self.fixed_contour_layer if which == 'fixed' else self.moving_contour_layer
            if old_layer is not None:
                try:
                    self.viewer.layers.remove(old_layer)
                except Exception:
                    pass

            viz = self.viewer.add_shapes(
                [contour], shape_type='path',
                edge_color=edge_color, edge_width=3, name=display_name)

            if which == 'fixed':
                self.fixed_contour = contour
                self.fixed_contour_layer = viz
            else:
                self.moving_contour = contour
                self.moving_contour_layer = viz

            self._update_contour_status()
            print(f"✓ Extracted {which} contour from '{layer_name}': {len(contour)} points")

        except Exception as e:
            QMessageBox.critical(None, "Error",
                                 f"Failed to extract {which} contour:\n{e}")
            import traceback
            traceback.print_exc()

    def _extract_image_contour(self, layer):
        """
        Extract the dominant boundary from a napari Image layer using
        Otsu thresholding with morphological clean-up (Canny as fallback).

        Returns an Nx2 array of world-coordinate boundary points, or None.
        """
        image = np.array(layer.data)

        # Convert to grayscale
        if len(image.shape) == 3:
            if image.shape[2] >= 3:
                gray = (0.299 * image[:, :, 0] +
                        0.587 * image[:, :, 1] +
                        0.114 * image[:, :, 2])
            else:
                gray = image[:, :, 0].astype(float)
        else:
            gray = image.astype(float)

        gray = (gray - gray.min()) / (gray.max() - gray.min() + 1e-8)
        smoothed = gaussian_filter(gray, sigma=self.edge_sigma)

        # Tissue tends to be darker than background
        otsu_threshold = filters.threshold_otsu(smoothed)
        tissue_mask = smoothed < otsu_threshold
        tissue_mask = morphology.binary_closing(tissue_mask, morphology.disk(3))
        tissue_mask = morphology.binary_opening(tissue_mask, morphology.disk(2))
        tissue_mask = morphology.remove_small_objects(tissue_mask, min_size=100)
        tissue_mask = morphology.remove_small_holes(tissue_mask, area_threshold=100)

        contours = measure.find_contours(tissue_mask.astype(float), 0.5)
        if not contours:
            edges = feature.canny(smoothed, sigma=self.edge_sigma)
            contours = measure.find_contours(edges.astype(float), 0.5)

        if not contours:
            QMessageBox.warning(None, "No Contour",
                                f"Could not extract a contour from '{layer.name}'.")
            return None

        largest = max(contours, key=len)

        # Transform pixel coords → world coords
        scale = np.array(layer.scale)
        translate = np.array(layer.translate)
        affine = np.array(layer.affine.affine_matrix)

        world = largest * scale + translate
        if not np.allclose(affine, np.eye(3)):
            ones = np.ones((len(world), 1))
            world = (affine @ np.hstack([world, ones]).T).T[:, :2]

        return world

    def _extract_points_contour(self, layer):
        """
        Extract the boundary of a napari Points layer using an alpha shape
        (concave hull).  Falls back to convex hull if alpha shape fails.

        Returns an Nx2 array of world-coordinate boundary points, or None.
        """
        points = np.array(layer.data)
        if points.ndim == 1:
            points = points[np.newaxis, :]
        pts2d = points[:, :2]   # handle 3-D data gracefully

        if len(pts2d) < 4:
            QMessageBox.warning(None, "Insufficient Points",
                                "Need at least 4 points for alpha shape.")
            return None

        boundary = self._compute_alpha_shape(pts2d, self.alpha)
        if boundary is None or len(boundary) < 3:
            QMessageBox.warning(None, "Alpha Shape Failed",
                                "Could not compute alpha shape. "
                                "Try adjusting the Alpha parameter.")
            return None

        return boundary

    # ------------------------------------------------------------------
    # ICP alignment
    # ------------------------------------------------------------------

    def _align_contours(self):
        """Align the moving contour to the fixed contour using ICP."""
        if self.fixed_contour is None:
            QMessageBox.warning(None, "No Fixed Contour",
                                "Please extract the fixed contour first.")
            return
        if self.moving_contour is None:
            QMessageBox.warning(None, "No Moving Contour",
                                "Please extract the moving contour first.")
            return

        try:
            transform_matrix, transformed_points, error = self._icp(
                self.moving_contour, self.fixed_contour,
                max_iterations=self.icp_max_iterations,
                tolerance=self.icp_tolerance)

            self.last_transform = {
                'matrix': transform_matrix,
                'error': error,
                'method': 'contour_icp',
            }

            # Update moving contour visualisation
            if self.moving_contour_layer is not None:
                try:
                    self.viewer.layers.remove(self.moving_contour_layer)
                except Exception:
                    pass

            self.moving_contour_layer = self.viewer.add_shapes(
                [transformed_points], shape_type='path',
                edge_color='orange', edge_width=3, name='Moving Contour (Aligned)')

            QMessageBox.information(
                None, "ICP Complete",
                f"Contour alignment complete!\n"
                f"Final error: {error:.4f}\n\n"
                "Click 'Apply Transform to Moving Layer' to apply.")
            print(f"✓ ICP alignment complete. Error: {error:.4f}")
            print(f"  Transform matrix:\n{transform_matrix}")

        except Exception as e:
            QMessageBox.critical(None, "Error", f"ICP alignment failed:\n{e}")
            print(f"✗ ICP error: {e}")

    def _icp(self, source, target, max_iterations=100, tolerance=1e-6):
        """
        Iterative Closest Point algorithm for 2-D point set registration.

        Args:
            source: Nx2 source points (to be transformed)
            target: Mx2 target points (reference, stays fixed)
            max_iterations: Maximum ICP iterations
            tolerance: Convergence tolerance

        Returns:
            transform_matrix: 3×3 homogeneous transformation matrix
            transformed_points: Transformed source points
            error: Final mean nearest-neighbour distance
        """
        src = source.copy()
        transform_matrix = np.eye(3)
        prev_error = float('inf')

        for iteration in range(max_iterations):
            nbrs = NearestNeighbors(n_neighbors=1, algorithm='kd_tree').fit(target)
            distances, indices = nbrs.kneighbors(src)
            matched_target = target[indices.flatten()]

            src_centroid = np.mean(src, axis=0)
            tgt_centroid = np.mean(matched_target, axis=0)

            src_centered = src - src_centroid
            tgt_centered = matched_target - tgt_centroid

            H = src_centered.T @ tgt_centered
            U, S, Vt = np.linalg.svd(H)
            R = Vt.T @ U.T

            if np.linalg.det(R) < 0:
                Vt[-1, :] *= -1
                R = Vt.T @ U.T

            t = tgt_centroid - R @ src_centroid

            T = np.eye(3)
            T[:2, :2] = R
            T[:2, 2] = t

            ones = np.ones((len(src), 1))
            src = (T @ np.hstack([src, ones]).T).T[:, :2]
            transform_matrix = T @ transform_matrix

            error = np.mean(distances)
            if abs(prev_error - error) < tolerance:
                print(f"  ICP converged at iteration {iteration + 1}")
                break
            prev_error = error

        return transform_matrix, src, error

    # ------------------------------------------------------------------
    # Apply transform
    # ------------------------------------------------------------------

    def _apply_transform(self):
        """Apply the ICP transform to the moving layer (and associated layers)."""
        if self.last_transform is None:
            QMessageBox.warning(None, "No Transform",
                                "Please align contours first.")
            return

        import napari.layers as nl

        moving_name = self.moving_combo.currentText()
        moving_layer = self._get_layer(moving_name)
        if moving_layer is None:
            QMessageBox.warning(None, "Moving Layer Not Found",
                                f"Layer '{moving_name}' not found.")
            return

        transform_matrix = self.last_transform['matrix']

        # Always transform the moving layer plus any layers from the same data source
        layers_to_transform = [moving_layer] + self._associated_layers(moving_layer)

        try:
            for lyr in layers_to_transform:
                if isinstance(lyr, nl.Image):
                    self._apply_transform_to_image(lyr, transform_matrix)
                    print(f"✓ Applied transform to image layer '{lyr.name}'")
                elif isinstance(lyr, nl.Points):
                    self._apply_transform_to_points(lyr, transform_matrix)
                    print(f"✓ Applied transform to points layer '{lyr.name}'")

            n = len(layers_to_transform)
            QMessageBox.information(
                None, "Transform Applied",
                f"ICP transformation applied to {n} layer(s).\n"
                "Use 'Save Transform' to persist changes.")

        except Exception as e:
            QMessageBox.critical(None, "Error", f"Failed to apply transform:\n{e}")
            import traceback
            traceback.print_exc()

    def _apply_transform_to_image(self, layer, transform_matrix):
        """Apply a 3×3 homogeneous transform to a napari Image layer."""
        icp_rotation = transform_matrix[:2, :2]
        current_translate = np.array(layer.translate)
        current_affine = np.array(layer.affine.affine_matrix)

        origin_world = current_translate.copy()
        if not np.allclose(current_affine, np.eye(3)):
            h = np.array([origin_world[0], origin_world[1], 1.0])
            origin_world = (current_affine @ h)[:2]

        origin_h = np.array([origin_world[0], origin_world[1], 1.0])
        new_origin = (transform_matrix @ origin_h)[:2]

        new_affine = np.eye(3)
        new_affine[:2, :2] = icp_rotation

        R_inv = np.linalg.inv(icp_rotation)
        new_translate = R_inv @ new_origin

        layer.translate = new_translate.tolist()
        layer.affine = new_affine

    def _apply_transform_to_points(self, layer, transform_matrix):
        """
        Apply a 3×3 homogeneous transform to a napari Points layer.
        Bakes the result into the layer's data and resets affine to identity.
        """
        data = layer.data.copy()
        pts2d = data[:, :2]

        # Incorporate any existing affine first
        current_affine = np.array(layer.affine.affine_matrix)
        if not np.allclose(current_affine, np.eye(3)):
            ones = np.ones((len(pts2d), 1))
            pts2d = (current_affine @ np.hstack([pts2d, ones]).T).T[:, :2]

        ones = np.ones((len(pts2d), 1))
        transformed = (transform_matrix @ np.hstack([pts2d, ones]).T).T[:, :2]

        if data.shape[1] > 2:
            data[:, :2] = transformed
        else:
            data = transformed

        layer.data = data
        layer.affine = np.eye(3)

    # ------------------------------------------------------------------
    # Utility: clear, status
    # ------------------------------------------------------------------

    def _clear_contours(self):
        """Remove contour visualisation layers and reset contour state."""
        for attr in ('fixed_contour_layer', 'moving_contour_layer'):
            lyr = getattr(self, attr)
            if lyr is not None:
                try:
                    self.viewer.layers.remove(lyr)
                except ValueError:
                    pass
                setattr(self, attr, None)

        self.fixed_contour = None
        self.moving_contour = None
        self.last_transform = None
        self._update_contour_status()
        print("✓ Contours cleared")

    def _update_contour_status(self):
        fixed_s = f"{len(self.fixed_contour)} pts" if self.fixed_contour is not None else "-"
        moving_s = f"{len(self.moving_contour)} pts" if self.moving_contour is not None else "-"
        self.contour_status.setText(f"Fixed: {fixed_s}   Moving: {moving_s}")

    # ------------------------------------------------------------------
    # Save / Restore (OmicsLayer-backed layers only)
    # ------------------------------------------------------------------

    def _get_moving_config(self):
        """
        Return the omics config dict for the current moving layer, or None.
        Shows a warning if the layer has no associated OmicsLayer YAML.
        """
        moving_name = self.moving_combo.currentText()
        moving_layer = self._get_layer(moving_name)
        if moving_layer is None:
            QMessageBox.warning(None, "No Moving Layer",
                                "Please select a moving layer.")
            return None, None

        yaml_path = getattr(moving_layer, 'metadata', {}).get('_omics_yaml_path', '')
        config = next(
            (c for c in self.configs if str(c.get('path', '')) == yaml_path),
            None)

        if config is None:
            QMessageBox.warning(
                None, "No YAML Config",
                f"Layer '{moving_name}' has no associated OmicsLayer YAML.\n"
                "Save/Restore is only available for layers loaded from OmicsLayer YAML files.")
            return None, None

        return moving_layer, config

    def _save_transformation(self):
        """Save current layer state (translate/scale/affine/points) to YAML."""
        import napari.layers as nl

        moving_layer, config = self._get_moving_config()
        if config is None:
            return

        yaml_path = str(config['path'])
        filename, _ = QFileDialog.getSaveFileName(
            None, "Save Transform to YAML",
            yaml_path, "YAML Files (*.yaml *.yml)")
        if not filename:
            return

        try:
            with open(config['path'], 'r', encoding='utf-8') as f:
                yaml_data = yaml.safe_load(f)

            # Collect all layers from the same source
            layers_same_src = [moving_layer] + self._associated_layers(moving_layer)

            for lyr in layers_same_src:
                if isinstance(lyr, nl.Image):
                    self._update_yaml_image_state(yaml_data, lyr, config)
                elif isinstance(lyr, nl.Points):
                    self._update_yaml_points_state(yaml_data, lyr, config)

            with open(filename, 'w', encoding='utf-8') as f:
                yaml.dump(yaml_data, f, default_flow_style=False, sort_keys=False)

            QMessageBox.information(None, "Saved",
                                    f"Transform saved to:\n{filename}")
            print(f"✓ Transform saved to {filename}")

        except Exception as e:
            QMessageBox.critical(None, "Error", f"Failed to save:\n{e}")
            import traceback
            traceback.print_exc()

    def _update_yaml_image_state(self, yaml_data: dict, layer, config: dict):
        """Write current image layer translate/scale/affine into yaml_data."""
        translate = [float(v) for v in layer.translate]
        scale = [float(v) for v in layer.scale]
        affine = np.array(layer.affine.affine_matrix)

        if config.get('type') == 'MechanomicsLayer' and 'Mechanomics' in yaml_data:
            ref = yaml_data['Mechanomics'].setdefault('reference_image', {})
            ref['translate'] = translate
            ref['scale'] = scale
            if not np.allclose(affine, np.eye(3)):
                ref['affine'] = affine.tolist()
            elif 'affine' in ref:
                del ref['affine']
            if 'registration' in ref:
                del ref['registration']
        else:
            section = yaml_data.setdefault('layer_transforms', {})
            section[layer.name] = {'translate': translate, 'scale': scale}
            if not np.allclose(affine, np.eye(3)):
                section[layer.name]['affine'] = affine.tolist()

    def _update_yaml_points_state(self, yaml_data: dict, layer, config: dict):
        """Write current points layer coordinates into yaml_data."""
        pts = layer.data[:, :2]

        if config.get('type') == 'MechanomicsLayer' and 'Mechanomics' in yaml_data:
            niches = yaml_data['Mechanomics'].get('niches', [])
            if isinstance(niches, list) and len(niches) == len(pts):
                for i, niche in enumerate(niches):
                    if 'position' in niche:
                        niche['position']['y'] = float(pts[i][0])
                        niche['position']['x'] = float(pts[i][1])
                print(f"✓ Updated {len(pts)} niche positions in YAML")
        else:
            section = yaml_data.setdefault('layer_transforms', {})
            section[layer.name] = {
                'points': [[float(p[0]), float(p[1])] for p in pts]
            }

    def _restore_original_position(self):
        """Restore the moving layer (and associated layers) from their YAML config."""
        import napari.layers as nl

        moving_layer, config = self._get_moving_config()
        if config is None:
            return

        try:
            with open(config['path'], 'r', encoding='utf-8') as f:
                yaml_data = yaml.safe_load(f)

            yaml_path = str(config['path'])
            layers_same_src = [moving_layer] + self._associated_layers(moving_layer)

            if config.get('type') == 'MechanomicsLayer':
                self._restore_mechanomics(yaml_data, layers_same_src)
            else:
                # Generic restore: just reset affine to identity
                for lyr in layers_same_src:
                    lyr.affine = np.eye(3)
                QMessageBox.information(
                    None, "Restore",
                    "Affine reset to identity.\n"
                    "(Full coordinate restore is only supported for MechanomicsLayer.)")

            self.last_transform = None
            self._clear_contours()

            QMessageBox.information(
                None, "Restore Complete",
                f"Layer '{moving_layer.name}' restored to original position.")
            print(f"✓ Restored '{moving_layer.name}' to original position")

        except FileNotFoundError:
            QMessageBox.critical(None, "Error",
                                 f"YAML file not found:\n{config['path']}")
        except Exception as e:
            QMessageBox.critical(None, "Error",
                                 f"Failed to restore:\n{e}")
            import traceback
            traceback.print_exc()

    def _restore_mechanomics(self, yaml_data: dict, layers: list):
        """Restore Mechanomics image + niches layers from YAML data."""
        import napari.layers as nl

        mech = yaml_data.get('Mechanomics', {})
        ref_img = mech.get('reference_image', {})

        for lyr in layers:
            if isinstance(lyr, nl.Image):
                lyr.affine = np.eye(3)
                if 'translate' in ref_img:
                    lyr.translate = ref_img['translate']
                    print(f"✓ Restored translate: {ref_img['translate']}")
                if 'scale' in ref_img:
                    lyr.scale = ref_img['scale']
                    print(f"✓ Restored scale: {ref_img['scale']}")

            elif isinstance(lyr, nl.Points):
                lyr.affine = np.eye(3)
                niches = mech.get('niches', [])
                if isinstance(niches, list) and len(niches) == len(lyr.data):
                    coords = []
                    for niche in niches:
                        if 'position' in niche:
                            coords.append([niche['position']['y'],
                                           niche['position']['x']])
                    if len(coords) == len(lyr.data):
                        lyr.data = np.array(coords)
                        print(f"✓ Restored {len(coords)} niches to original positions")

    # ------------------------------------------------------------------
    # Alpha shape (unchanged)
    # ------------------------------------------------------------------

    def _compute_alpha_shape(self, points, alpha):
        """
        Compute alpha shape (concave hull) of a set of points.

        Args:
            points: Nx2 array of point coordinates
            alpha: Alpha parameter (smaller = more detailed, larger = smoother)

        Returns:
            Ordered boundary points forming the alpha shape, or convex hull fallback.
        """
        if len(points) < 4:
            return None

        tri = Delaunay(points)
        edges = set()

        for simplex in tri.simplices:
            for i in range(3):
                p1_idx = simplex[i]
                p2_idx = simplex[(i + 1) % 3]

                p1 = points[p1_idx]
                p2 = points[p2_idx]
                p3 = points[simplex[(i + 2) % 3]]

                a = np.linalg.norm(p1 - p2)
                b = np.linalg.norm(p2 - p3)
                c = np.linalg.norm(p3 - p1)

                s = (a + b + c) / 2
                area = np.sqrt(max(s * (s - a) * (s - b) * (s - c), 0))

                circumradius = (a * b * c) / (4 * area) if area > 0 else float('inf')

                if circumradius < alpha:
                    edge = tuple(sorted([p1_idx, p2_idx]))
                    if edge in edges:
                        edges.remove(edge)
                    else:
                        edges.add(edge)

        if not edges:
            from scipy.spatial import ConvexHull
            hull = ConvexHull(points)
            return points[hull.vertices]

        edge_list = list(edges)

        adjacency = {}
        for e in edge_list:
            for p in e:
                adjacency.setdefault(p, []).append(e)

        ordered_points = []
        current_edge = edge_list[0]
        current_point = current_edge[0]
        visited_edges = {current_edge}
        ordered_points.append(points[current_point])

        while len(visited_edges) < len(edge_list):
            next_point = current_edge[1] if current_edge[0] == current_point else current_edge[0]
            ordered_points.append(points[next_point])

            found_next = False
            for edge in adjacency.get(next_point, []):
                if edge not in visited_edges:
                    current_edge = edge
                    current_point = next_point
                    visited_edges.add(edge)
                    found_next = True
                    break

            if not found_next:
                break

        return np.array(ordered_points)
