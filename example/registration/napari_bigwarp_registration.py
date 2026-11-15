"""
Simplified Napari-based Image Registration with Landmark Transforms

Essential features only:
- Interactive landmark placement on moving and fixed images
- Thin-plate spline (TPS) transformation
- Real-time preview of transformed image
"""

import numpy as np
import napari
from scipy.spatial import distance_matrix
from scipy.ndimage import map_coordinates
from pathlib import Path
from qtpy.QtWidgets import QPushButton, QVBoxLayout, QWidget, QLabel
import pandas as pd


class ThinPlateSplineTransform:
    """Thin-Plate Spline transformation with BigWarp-like smoothing"""
    
    def __init__(self, source_points: np.ndarray, target_points: np.ndarray, smoothing: float = 1.0):
        self.source_points = source_points
        self.target_points = target_points
        self.smoothing = smoothing  # Increased default smoothing
        self._setup_transform()
    
    def _setup_transform(self):
        """Setup the TPS transformation matrices with regularization"""
        n = len(self.source_points)
        
        # Compute pairwise distances and TPS kernel
        K = self._compute_kernel_matrix(self.source_points, self.source_points)
        
        # Add smoothing to diagonal (regularization)
        K_reg = K + self.smoothing * np.eye(n)
        
        # Build the linear system
        P = np.hstack([np.ones((n, 1)), self.source_points])
        L_upper = np.hstack([K_reg, P])
        L_lower = np.hstack([P.T, np.zeros((3, 3))])
        L = np.vstack([L_upper, L_lower])
        
        # Solve for x and y separately
        Y_x = np.vstack([self.target_points[:, 0].reshape(-1, 1), np.zeros((3, 1))])
        Y_y = np.vstack([self.target_points[:, 1].reshape(-1, 1), np.zeros((3, 1))])
        
        try:
            self.weights_x = np.linalg.solve(L, Y_x).flatten()
            self.weights_y = np.linalg.solve(L, Y_y).flatten()
        except np.linalg.LinAlgError:
            # Fallback to least squares if singular
            self.weights_x = np.linalg.lstsq(L, Y_x, rcond=None)[0].flatten()
            self.weights_y = np.linalg.lstsq(L, Y_y, rcond=None)[0].flatten()
    
    @staticmethod
    def _compute_kernel_matrix(points1: np.ndarray, points2: np.ndarray) -> np.ndarray:
        """Compute TPS radial basis function kernel matrix"""
        dist_matrix = distance_matrix(points1, points2)
        # TPS kernel: r^2 * log(r), use epsilon to avoid log(0)
        eps = 1e-12
        K = np.where(dist_matrix > eps, dist_matrix**2 * np.log(dist_matrix + eps), 0)
        return K
    
    def transform(self, points: np.ndarray) -> np.ndarray:
        """Apply TPS transformation to points with boundary handling"""
        n = len(self.source_points)
        K = self._compute_kernel_matrix(points, self.source_points)
        P = np.hstack([np.ones((len(points), 1)), points])
        L = np.hstack([K, P])
        
        transformed_x = L @ self.weights_x
        transformed_y = L @ self.weights_y
        
        # Apply boundary damping for points far from landmarks
        damping_factor = self._compute_boundary_damping(points)
        
        # Blend with affine component for distant points
        affine_x = self.weights_x[-3] + self.weights_x[-2] * points[:, 0] + self.weights_x[-1] * points[:, 1]
        affine_y = self.weights_y[-3] + self.weights_y[-2] * points[:, 0] + self.weights_y[-1] * points[:, 1]
        
        # Blend transformation: full TPS near landmarks, affine far away
        blended_x = damping_factor * transformed_x + (1 - damping_factor) * affine_x
        blended_y = damping_factor * transformed_y + (1 - damping_factor) * affine_y
        
        # Additional constraint: limit maximum displacement far from landmarks
        displacement_x = blended_x - points[:, 0]
        displacement_y = blended_y - points[:, 1]
        
        # Compute max reasonable displacement from landmark movements
        landmark_displacement = np.linalg.norm(self.target_points - self.source_points, axis=1)
        max_displacement = np.percentile(landmark_displacement, 95) * 1.5
        
        # Clamp extreme displacements
        displacement_magnitude = np.sqrt(displacement_x**2 + displacement_y**2)
        scale_factor = np.minimum(1.0, max_displacement / (displacement_magnitude + 1e-10))
        scale_factor = np.where(damping_factor > 0.5, 1.0, scale_factor)  # Only clamp far regions
        
        final_x = points[:, 0] + displacement_x * scale_factor
        final_y = points[:, 1] + displacement_y * scale_factor
        
        return np.column_stack([final_x, final_y])
    
    def _compute_boundary_damping(self, points: np.ndarray) -> np.ndarray:
        """Compute damping factor based on distance to landmarks"""
        if len(self.source_points) < 3:
            return np.ones(len(points))
        
        # Find distance to nearest landmark
        distances = distance_matrix(points, self.source_points)
        min_distances = np.min(distances, axis=1)
        
        # Compute characteristic scale from landmarks more conservatively
        landmark_distances = distance_matrix(self.source_points, self.source_points)
        # Exclude diagonal (self-distances)
        landmark_distances[landmark_distances == 0] = np.inf
        
        if np.all(landmark_distances == np.inf):
            return np.ones(len(points))
            
        # Use a very tight characteristic scale
        char_scale = np.percentile(landmark_distances[landmark_distances < np.inf], 10)
        
        # Very aggressive damping: TPS only within tight radius of landmarks
        damping_scale = max(char_scale * 0.5, 30.0)  # Tighter scale, minimum 30 pixels
        damping_factor = np.exp(-min_distances**2 / (2 * damping_scale**2))
        
        # More aggressive threshold
        damping_factor = np.where(damping_factor > 0.05, damping_factor, 0.0)
        
        return damping_factor
    
    def transform_image(self, image: np.ndarray, output_shape: tuple) -> np.ndarray:
        """Apply TPS transformation to an image with improved boundary handling"""
        rows, cols = output_shape
        row_coords, col_coords = np.meshgrid(np.arange(rows), np.arange(cols), indexing='ij')
        coords = np.column_stack([row_coords.ravel(), col_coords.ravel()])
        
        # Inverse mapping: output -> source using the updated transform method
        inverse_tps = ThinPlateSplineTransform(self.target_points, self.source_points, self.smoothing)
        source_coords = inverse_tps.transform(coords)
        source_coords_transposed = source_coords.T
        
        # Better boundary handling - use mirroring instead of constant
        source_coords_transposed[0] = np.clip(source_coords_transposed[0], 0, image.shape[0] - 1)
        source_coords_transposed[1] = np.clip(source_coords_transposed[1], 0, image.shape[1] - 1)
        
        if image.ndim == 2:
            # Use higher-order interpolation and mirror boundary
            transformed = map_coordinates(
                image, source_coords_transposed, 
                order=2, mode='reflect', prefilter=True
            )
            transformed = transformed.reshape(output_shape)
        else:
            transformed = np.zeros((*output_shape, image.shape[2]))
            for i in range(image.shape[2]):
                transformed[:, :, i] = map_coordinates(
                    image[:, :, i], source_coords_transposed, 
                    order=2, mode='reflect', prefilter=True
                ).reshape(output_shape)
        
        return transformed


class SimplifiedRegistration:
    """Simplified interactive image registration using napari"""
    
    def __init__(self, fixed_image=None, moving_image=None, fixed_points=None,
                 spatial_scale=0.25, image_scale=2.5, padding=200):
        """
        Args:
            fixed_image: Fixed image array (or None to use fixed_points)
            moving_image: Moving image array
            fixed_points: Fixed points in spatial data coordinates (row, col)
            spatial_scale: Spatial coordinates scale (um per data unit)
            image_scale: Image pixel scale (um per pixel)
            padding: Pixels to pad around moving image for transformation (default 200)
        """
        # Store calibrations
        self.spatial_scale = spatial_scale
        self.image_scale = image_scale
        self.padding = padding
        
        # Pre-calibrate fixed points to pixel space if provided
        if fixed_points is not None:
            # Convert spatial points to pixel coordinates
            # spatial_scale is um per unit, image_scale is um per pixel
            # So pixels = spatial_coords * (spatial_scale / image_scale)
            conversion_factor = spatial_scale / image_scale
            self.fixed_points_data = fixed_points * conversion_factor
        else:
            self.fixed_points_data = None
        
        # Store original moving image for display
        self.moving_image = moving_image
        
        # Create padded version for transformation only
        self.moving_image_padded, self.padding_offset = self._extend_image_with_padding(moving_image, padding)
        
        # Store raw image data
        self.fixed_image = fixed_image
        self.transformed_image = None
        
        # Create viewer and setup
        self.viewer = napari.Viewer()
        self._setup_layers()
        self._add_controls()
    
    def _extend_image_with_padding(self, image, padding):
        """Extend image with white padding"""
        if image.ndim == 2:
            # Grayscale image
            padded = np.pad(image, ((padding, padding), (padding, padding)), 
                          mode='constant', constant_values=1.0)
        else:
            # Color image
            padded = np.pad(image, ((padding, padding), (padding, padding), (0, 0)), 
                          mode='constant', constant_values=1.0)
        
        offset = np.array([padding, padding])
        print(f"Extended moving image from {image.shape} to {padded.shape} with {padding}px white padding")
        return padded, offset
    
    def _setup_layers(self):
        """Setup napari layers without scaling - everything in unified pixel space"""
        # Add fixed layer (image or points)
        if self.fixed_image is not None:
            self.fixed_layer = self.viewer.add_image(
                self.fixed_image, 
                name="Fixed Image",
                colormap='green',
                blending='additive',
                opacity=0.7
            )
        else:
            # Spatial points pre-converted to pixel space
            self.fixed_layer = self.viewer.add_points(
                self.fixed_points_data,
                name="Spatial Points",
                face_color='lime',
                size=10
            )
        
        # Moving image (no scale)
        self.moving_layer = self.viewer.add_image(
            self.moving_image,
            name="Moving Image",
            colormap='magenta',
            blending='additive',
            opacity=0.7
        )
        
        # Landmark layers (no scale - everything in pixel space)
        self.fixed_landmarks = self.viewer.add_points(
            name="Fixed Landmarks",
            face_color='lime',
            border_color='white',
            size=50
        )
        
        self.moving_landmarks = self.viewer.add_points(
            name="Moving Landmarks",
            face_color='cyan',
            border_color='white',
            size=50
        )
        
        # Transformed layer
        self.transformed_layer = self.viewer.add_image(
            np.zeros_like(self.moving_image),
            name="Transformed",
            colormap='magenta',
            blending='additive',
            opacity=0.7,
            visible=False
        )
    
    def _add_controls(self):
        """Add control buttons"""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Instructions
        instructions = QLabel(
            "1. Select 'Fixed Landmarks' and click on fixed image\n"
            "2. Select 'Moving Landmarks' and click corresponding point\n"
            "3. Repeat for 3+ landmark pairs\n"
            "4. Click 'Apply Registration'"
        )
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        
        # Landmark count
        self.landmark_label = QLabel("Landmarks: 0 pairs")
        layout.addWidget(self.landmark_label)
        
        # Registration button
        register_btn = QPushButton("Apply Registration")
        register_btn.clicked.connect(self._apply_registration)
        layout.addWidget(register_btn)
        
        # Toggle button
        toggle_btn = QPushButton("Toggle Original/Transformed")
        toggle_btn.clicked.connect(self._toggle_view)
        layout.addWidget(toggle_btn)
        
        # Clear button
        clear_btn = QPushButton("Clear Landmarks")
        clear_btn.clicked.connect(self._clear_landmarks)
        layout.addWidget(clear_btn)
        
        widget.setLayout(layout)
        self.viewer.window.add_dock_widget(widget, name="Controls", area='right')
        
        # Connect events
        self.fixed_landmarks.events.data.connect(self._update_count)
        self.moving_landmarks.events.data.connect(self._update_count)
    
    def _update_count(self, event=None):
        """Update landmark count"""
        n_pairs = min(len(self.fixed_landmarks.data), len(self.moving_landmarks.data))
        self.landmark_label.setText(f"Landmarks: {n_pairs} pairs")
    
    def _get_landmark_pairs(self):
        """Get corresponding landmark pairs in viewer space"""
        # Get landmark data coordinates (already in pixel space after calibration)
        fixed_data = self.fixed_landmarks.data
        moving_data = self.moving_landmarks.data
        
        n_pairs = min(len(fixed_data), len(moving_data))
        if n_pairs < 3:
            return None, None
        
        # Get the current affine transform of the moving layer
        moving_affine = self.moving_layer.affine.affine_matrix
        
        print(f"\nMoving layer affine transform:")
        print(moving_affine)
        
        # Use landmarks as they are - they represent visual correspondence
        # Both fixed and moving landmarks are in viewer coordinate space
        fixed_pixels = fixed_data[:n_pairs]
        moving_pixels = moving_data[:n_pairs]
        
        # Print all landmark pairs for debugging
        print(f"\nTotal landmark pairs: {n_pairs}")
        print("Landmarks in viewer space (should be similar if placed at same position):")
        for i in range(n_pairs):
            print(f"  Pair {i+1}: Fixed {fixed_pixels[i]} <-> Moving {moving_pixels[i]}")
        
        return fixed_pixels, moving_pixels
    
    def _apply_registration(self):
        """Apply TPS registration using viewer space coordinates"""
        fixed_pixels, moving_pixels = self._get_landmark_pairs()
        
        if fixed_pixels is None:
            print("Need at least 3 landmark pairs")
            return
        
        try:
            print(f"\n=== Registration in Viewer Space ===")
            print(f"Fixed landmarks (viewer pixels): {fixed_pixels[:2]}")
            print(f"Moving landmarks (viewer pixels): {moving_pixels[:2]}")
            
            # Create TPS transform in viewer space: moving -> fixed
            tps = ThinPlateSplineTransform(moving_pixels, fixed_pixels)
            
            # Get the current affine transform
            moving_affine = self.moving_layer.affine.affine_matrix
            moving_affine_inv = np.linalg.inv(moving_affine)
            
            # Transform image by composing: output -> TPS inverse -> affine inverse -> sample
            output_shape = self._calculate_output_shape()
            self.transformed_image = self._transform_with_composed_transforms(
                self.moving_image, output_shape, tps, moving_affine_inv
            )
            
            # Update display
            self.transformed_layer.data = self.transformed_image
            self.transformed_layer.visible = True
            self.moving_layer.visible = False
            
            print(f"Registration complete: {len(fixed_pixels)} landmarks")
            print(f"Output shape: {output_shape}")
            
        except Exception as e:
            print(f"Registration error: {e}")
            import traceback
            traceback.print_exc()
    
    def _transform_image_with_tps(self, tps, output_shape, moving_world, fixed_world):
        """Transform moving image using TPS in pixel space"""
        # TPS is already in pixel space, use standard image transformation
        return tps.transform_image(self.moving_image, output_shape)
    
    def _transform_with_composed_transforms(self, image, output_shape, tps, affine_inv):
        """Apply composed transformation: TPS then affine inverse, using padded image"""
        rows, cols = output_shape
        row_coords, col_coords = np.meshgrid(np.arange(rows), np.arange(cols), indexing='ij')
        output_coords = np.column_stack([row_coords.ravel(), col_coords.ravel()])
        
        # Step 1: Apply inverse TPS to get viewer coordinates
        inverse_tps = ThinPlateSplineTransform(tps.target_points, tps.source_points, tps.smoothing)
        viewer_coords = inverse_tps.transform(output_coords)
        
        # Step 2: Apply inverse affine to get moving layer data coordinates
        viewer_homogeneous = np.column_stack([viewer_coords, np.ones(len(viewer_coords))])
        data_coords = (affine_inv @ viewer_homogeneous.T).T[:, :2]
        
        # Step 3: Add padding offset to sample from padded image
        # data_coords are in original moving image space, add offset for padded version
        padded_coords = data_coords + self.padding_offset
        
        # Step 4: Sample from padded image
        source_coords_transposed = padded_coords.T
        
        # Clamp to valid padded image bounds
        source_coords_transposed[0] = np.clip(source_coords_transposed[0], 0, self.moving_image_padded.shape[0] - 1)
        source_coords_transposed[1] = np.clip(source_coords_transposed[1], 0, self.moving_image_padded.shape[1] - 1)
        
        if self.moving_image_padded.ndim == 2:
            transformed = map_coordinates(
                self.moving_image_padded, source_coords_transposed, 
                order=3, mode='constant', cval=1.0, prefilter=True
            )
            transformed = transformed.reshape(output_shape)
        else:
            transformed = np.zeros((*output_shape, self.moving_image_padded.shape[2]))
            for i in range(self.moving_image_padded.shape[2]):
                transformed[:, :, i] = map_coordinates(
                    self.moving_image_padded[:, :, i], source_coords_transposed, 
                    order=3, mode='constant', cval=1.0, prefilter=True
                ).reshape(output_shape)
        
        return transformed
    
    def _apply_affine_to_image(self, image, affine_matrix):
        """Apply affine transformation to an image"""
        from scipy.ndimage import affine_transform
        
        # scipy's affine_transform expects inverse matrix
        # and only the linear part (2x2) and offset
        inverse_matrix = np.linalg.inv(affine_matrix)
        
        # Extract linear part and translation
        linear_part = inverse_matrix[:2, :2]
        offset = inverse_matrix[:2, 2]
        
        # Apply transformation
        if image.ndim == 2:
            transformed = affine_transform(
                image, 
                linear_part, 
                offset=offset,
                output_shape=image.shape,
                order=1,
                mode='constant',
                cval=0
            )
        else:
            transformed = np.zeros_like(image)
            for i in range(image.shape[2]):
                transformed[:, :, i] = affine_transform(
                    image[:, :, i],
                    linear_part,
                    offset=offset,
                    output_shape=image.shape,
                    order=1,
                    mode='constant',
                    cval=0
                )
        
        return transformed
    
    def _calculate_output_shape(self):
        """Calculate appropriate output image shape in data coordinates"""
        if self.fixed_image is not None:
            return self.fixed_image.shape
        
        # For spatial-to-image registration, use moving image size with some expansion
        base_h, base_w = self.moving_image.shape
        
        # Expand by 1.5x to ensure landmarks fit
        return (int(base_h * 1.5), int(base_w * 1.5))
    
    def _toggle_view(self):
        """Toggle between original and transformed"""
        if self.transformed_layer.visible:
            self.transformed_layer.visible = False
            self.moving_layer.visible = True
        else:
            self.transformed_layer.visible = True
            self.moving_layer.visible = False
    
    def _clear_landmarks(self):
        """Clear all landmarks"""
        self.fixed_landmarks.data = np.empty((0, 4))
        self.moving_landmarks.data = np.empty((0, 4))
        self._update_count()
        print("Landmarks cleared")
    
    def run(self):
        """Run the napari viewer"""
        napari.run()


def load_spatial_csv(csv_path: str) -> np.ndarray:
    """Load spatial coordinates from CSV"""
    df = pd.read_csv(csv_path)
    coords = df[['X Coordinate', 'Y Coordinate']].values.astype(np.float32)
    # Convert (x,y) to (row,col) for napari
    return np.column_stack([coords[:, 1], coords[:, 0]])


def load_image(file_path: str) -> np.ndarray:
    """Load and normalize image"""
    from skimage.io import imread
    from skimage.color import rgb2gray
    
    image = imread(file_path)
    if image.ndim == 3:
        image = rgb2gray(image)
    
    image = image.astype(np.float32)
    if image.max() > 1:
        image = image / 255.0
    
    return image


# Example usage
if __name__ == "__main__":
    # Load your data
    spatial_csv = r"C:\OneDrive\Research\Spatial Mechanical Mapping\spatial-transcriptomics-data\s_d14_kj_3\Spatial-Projection.csv"
    moving_img = r"C:\OneDrive\Research\Spatial Mechanical Mapping\bioafm-data\s-d14-kj-3\s_d14_kj_3.tiff"
    
    # Load data
    fixed_points = load_spatial_csv(spatial_csv)
    moving_image = load_image(moving_img)
    
    print(f"Loaded {len(fixed_points)} spatial points")
    print(f"Loaded moving image: {moving_image.shape}")
    
    # Create and run registration
    registration = SimplifiedRegistration(
        fixed_points=fixed_points,
        moving_image=moving_image
    )
    
    registration.run()
