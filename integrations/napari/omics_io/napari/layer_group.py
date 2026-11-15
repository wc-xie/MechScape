"""
Layer Group for Atomic Transformations

Manages groups of Napari layers that should transform together.
Replaces the problematic event-based _bind_layers mechanism.
"""

import threading
from typing import List, Optional, Any, Dict, Set
import numpy as np


class LayerGroup:
    """
    Manages groups of Napari layers that transform atomically.

    Solves problems with current _bind_layers approach:
    - Bidirectional sync instead of unidirectional
    - Atomic updates prevent race conditions
    - Thread-safe transformation locks
    - No event callback loops
    """

    def __init__(self, viewer: Any, name: str):
        """
        Initialize layer group.

        Args:
            viewer: Napari viewer instance
            name: Name for this layer group
        """
        self.viewer = viewer
        self.name = name
        self.layers: List[Any] = []
        self._transform_lock = threading.Lock()
        self._updating = False
        self._layer_types: Dict[Any, str] = {}  # Track layer types

    def add_layer(self, layer: Any) -> None:
        """
        Add layer to group.

        Args:
            layer: Napari layer to add
        """
        if layer not in self.layers:
            self.layers.append(layer)
            # Store layer type for transform handling
            layer_type = self._get_layer_type(layer)
            self._layer_types[layer] = layer_type
            print(f"✓ Added {layer.name} to group '{self.name}' (type: {layer_type})")

    def remove_layer(self, layer: Any) -> None:
        """
        Remove layer from group.

        Args:
            layer: Napari layer to remove
        """
        if layer in self.layers:
            self.layers.remove(layer)
            if layer in self._layer_types:
                del self._layer_types[layer]
            print(f"✓ Removed {layer.name} from group '{self.name}'")

    def clear(self) -> None:
        """Remove all layers from group"""
        self.layers.clear()
        self._layer_types.clear()

    def _get_layer_type(self, layer: Any) -> str:
        """Determine layer type"""
        layer_class = layer.__class__.__name__
        if 'Image' in layer_class:
            return 'image'
        elif 'Points' in layer_class:
            return 'points'
        elif 'Shapes' in layer_class:
            return 'shapes'
        elif 'Labels' in layer_class:
            return 'labels'
        else:
            return 'unknown'

    def apply_transform(self, affine_matrix: np.ndarray,
                       compose: bool = True) -> None:
        """
        Apply transformation to all layers atomically.

        Args:
            affine_matrix: 3x3 homogeneous transformation matrix
            compose: If True, compose with existing transform (default).
                    If False, replace existing transform.
        """
        with self._transform_lock:
            if self._updating:
                return

            self._updating = True
            try:
                for layer in self.layers:
                    layer_type = self._layer_types.get(layer, 'unknown')

                    if layer_type == 'image' and hasattr(layer, 'affine'):
                        # Image layers: update affine
                        if compose:
                            current = np.array(layer.affine.affine_matrix)
                            layer.affine = affine_matrix @ current
                        else:
                            layer.affine = affine_matrix

                    elif layer_type == 'points' and hasattr(layer, 'data'):
                        # Points layers: transform data directly
                        if len(layer.data) > 0:
                            # Get current data
                            current_data = np.array(layer.data)

                            # Apply transformation
                            ones = np.ones((len(current_data), 1))
                            homo = np.hstack([current_data, ones])
                            transformed = (affine_matrix @ homo.T).T[:, :2]

                            # Update layer data
                            layer.data = transformed

                    elif hasattr(layer, 'affine'):
                        # Other layers with affine property
                        if compose:
                            current = np.array(layer.affine.affine_matrix)
                            layer.affine = affine_matrix @ current
                        else:
                            layer.affine = affine_matrix

            finally:
                self._updating = False

    def set_affine(self, affine_matrix: np.ndarray) -> None:
        """
        Set absolute affine for all layers (not composed).

        Args:
            affine_matrix: 3x3 affine matrix to set
        """
        self.apply_transform(affine_matrix, compose=False)

    def set_scale(self, scale: np.ndarray) -> None:
        """
        Set scale for all layers.

        Args:
            scale: [sy, sx] scaling factors
        """
        with self._transform_lock:
            if self._updating:
                return

            self._updating = True
            try:
                for layer in self.layers:
                    if hasattr(layer, 'scale'):
                        layer.scale = scale
            finally:
                self._updating = False

    def set_translate(self, translate: np.ndarray) -> None:
        """
        Set translation for all layers.

        Args:
            translate: [ty, tx] translation
        """
        with self._transform_lock:
            if self._updating:
                return

            self._updating = True
            try:
                for layer in self.layers:
                    if hasattr(layer, 'translate'):
                        layer.translate = translate
            finally:
                self._updating = False

    def reset_transforms(self) -> None:
        """Reset all layer transforms to identity"""
        identity = np.eye(3)
        self.set_affine(identity)
        self.set_scale(np.array([1.0, 1.0]))
        self.set_translate(np.array([0.0, 0.0]))

    def get_bounds(self) -> Dict[str, float]:
        """
        Get bounding box of all layers in group.

        Returns:
            Dictionary with min_x, max_x, min_y, max_y in world coordinates
        """
        all_bounds = []

        for layer in self.layers:
            try:
                # Try to get layer extent
                if hasattr(layer, 'extent'):
                    extent = layer.extent
                    # Extent is in world coordinates
                    all_bounds.append({
                        'min_y': extent.world[0, 0],
                        'max_y': extent.world[0, 1],
                        'min_x': extent.world[1, 0],
                        'max_x': extent.world[1, 1]
                    })
            except:
                pass

        if not all_bounds:
            return {'min_x': 0.0, 'max_x': 0.0, 'min_y': 0.0, 'max_y': 0.0}

        # Combine bounds
        return {
            'min_x': min(b['min_x'] for b in all_bounds),
            'max_x': max(b['max_x'] for b in all_bounds),
            'min_y': min(b['min_y'] for b in all_bounds),
            'max_y': max(b['max_y'] for b in all_bounds)
        }

    def set_visible(self, visible: bool) -> None:
        """
        Set visibility for all layers in group.

        Args:
            visible: True to show, False to hide
        """
        for layer in self.layers:
            layer.visible = visible

    def set_opacity(self, opacity: float) -> None:
        """
        Set opacity for all layers in group.

        Args:
            opacity: Opacity value 0.0-1.0
        """
        for layer in self.layers:
            if hasattr(layer, 'opacity'):
                layer.opacity = opacity

    def get_layer_names(self) -> List[str]:
        """Get names of all layers in group"""
        return [layer.name for layer in self.layers]

    def contains_layer(self, layer: Any) -> bool:
        """Check if layer is in this group"""
        return layer in self.layers

    def enable_bindings(self) -> None:
        """
        Enable layer binding - layers will move together when manually transformed.

        Uses affine event to keep all layers synchronized.
        """
        if not self.layers:
            return

        # Find the primary layer (usually image layer)
        primary_layer = None
        for layer in self.layers:
            layer_type = self._layer_types.get(layer, 'unknown')
            if layer_type == 'image':
                primary_layer = layer
                break

        # If no image layer, use first layer
        if primary_layer is None:
            primary_layer = self.layers[0]

        # Bind all other layers to follow the primary layer
        for layer in self.layers:
            if layer is primary_layer:
                continue
            self._bind_layer_pair(primary_layer, layer)

        print(f"✓ Enabled bindings for group '{self.name}' (primary: {primary_layer.name})")

    def _bind_layer_pair(self, source_layer: Any, target_layer: Any) -> None:
        """
        Bind target layer to follow source layer transformations.

        Args:
            source_layer: Layer to follow
            target_layer: Layer that will be updated
        """
        if not hasattr(source_layer, 'events') or not hasattr(source_layer.events, 'affine'):
            return

        target_type = self._layer_types.get(target_layer, 'unknown')

        # Store INITIAL state at binding time (immutable ground truth)
        initial_source_affine = [np.array(source_layer.affine.affine_matrix).copy()]

        # For points, store original data as immutable ground truth
        if target_type == 'points' and hasattr(target_layer, 'data') and len(target_layer.data) > 0:
            original_points_data = [np.array(target_layer.data).copy()]
        else:
            original_points_data = [None]

        # Use a mutable container to track if we're currently updating (prevent recursion)
        is_updating = [False]

        def rebind_initial_state():
            """Rebind the initial state to current state (call after manual adjustments)."""
            initial_source_affine[0] = np.array(source_layer.affine.affine_matrix).copy()
            if target_type == 'points' and hasattr(target_layer, 'data') and len(target_layer.data) > 0:
                original_points_data[0] = np.array(target_layer.data).copy()
            print(f"  [INFO] Rebinding initial state for {target_layer.name}")

        # Store rebind function on the layer for external access
        target_layer._rebind_initial_state = rebind_initial_state

        def sync_transform(_):
            """Sync transform from source to target using total transform from initial."""
            if is_updating[0]:
                return

            is_updating[0] = True
            try:
                current_source_affine = np.array(source_layer.affine.affine_matrix)

                # Compute TOTAL user transform from initial state:
                # total_transform = current @ inv(initial)
                # This captures ALL user operations (flip + move + rotate + ...)
                try:
                    initial_inv = np.linalg.inv(initial_source_affine[0])
                    total_user_transform = current_source_affine @ initial_inv
                except np.linalg.LinAlgError:
                    # Singular matrix, skip
                    return

                if target_type == 'points' and original_points_data[0] is not None:
                    # Apply TOTAL transform to ORIGINAL data (ground truth)
                    # This avoids accumulation errors
                    orig_data = original_points_data[0]
                    ones = np.ones((len(orig_data), 1))
                    homo = np.hstack([orig_data, ones])
                    transformed = (total_user_transform @ homo.T).T[:, :2]
                    target_layer.data = transformed

            except Exception as e:
                print(f"  [WARNING] Could not sync transform: {e}")
            finally:
                is_updating[0] = False

        # Connect to affine event
        source_layer.events.affine.connect(sync_transform)

        # Also connect to scale and translate events
        if hasattr(source_layer.events, 'scale'):
            def sync_scale(_):
                if is_updating[0]:
                    return
                is_updating[0] = True
                try:
                    if target_type != 'points':
                        target_layer.scale = source_layer.scale
                finally:
                    is_updating[0] = False
            source_layer.events.scale.connect(sync_scale)

        if hasattr(source_layer.events, 'translate'):
            def sync_translate(_):
                if is_updating[0]:
                    return
                is_updating[0] = True
                try:
                    if target_type != 'points':
                        target_layer.translate = source_layer.translate
                finally:
                    is_updating[0] = False
            source_layer.events.translate.connect(sync_translate)

    def __len__(self) -> int:
        """Number of layers in group"""
        return len(self.layers)

    def __repr__(self) -> str:
        """String representation"""
        layer_names = ', '.join(self.get_layer_names())
        return f"LayerGroup(name='{self.name}', layers=[{layer_names}])"


class LayerGroupManager:
    """
    Manages multiple layer groups in a viewer.

    Provides high-level interface for organizing layers into groups.
    """

    def __init__(self, viewer: Any):
        """
        Initialize layer group manager.

        Args:
            viewer: Napari viewer instance
        """
        self.viewer = viewer
        self.groups: Dict[str, LayerGroup] = {}

    def create_group(self, name: str) -> LayerGroup:
        """
        Create a new layer group.

        Args:
            name: Name for the group

        Returns:
            LayerGroup instance

        Raises:
            ValueError: If group with this name already exists
        """
        if name in self.groups:
            raise ValueError(f"Group '{name}' already exists")

        group = LayerGroup(self.viewer, name)
        self.groups[name] = group
        print(f"✓ Created layer group: {name}")
        return group

    def get_group(self, name: str) -> Optional[LayerGroup]:
        """Get group by name"""
        return self.groups.get(name)

    def remove_group(self, name: str) -> None:
        """Remove a group"""
        if name in self.groups:
            del self.groups[name]
            print(f"✓ Removed layer group: {name}")

    def find_groups_containing(self, layer: Any) -> List[str]:
        """Find all groups containing a specific layer"""
        containing = []
        for name, group in self.groups.items():
            if group.contains_layer(layer):
                containing.append(name)
        return containing

    def list_groups(self) -> List[str]:
        """List all group names"""
        return list(self.groups.keys())

    def __repr__(self) -> str:
        """String representation"""
        groups_str = '\n  '.join(
            f"{name}: {len(group)} layers"
            for name, group in sorted(self.groups.items())
        )
        return f"LayerGroupManager(\n  {groups_str}\n)"
