"""
Spatial Omics Layer

Extends OmicsLayer with coordinate system management for spatial omics data.
All spatial omics types (AFM, ST, IF, etc.) inherit from this class.
"""

from typing import List, Tuple, Optional, Any, Dict
import numpy as np
from pathlib import Path

from .omics_layer import OmicsLayer, OmicsMetadata, Niche, ReferenceImage
from ..coordinates import CoordinateSpace, CoordinateSystem


class SpatialOmicsLayer(OmicsLayer):
    """
    Base class for spatial omics with coordinate management.

    Provides coordinate transformation capabilities, allowing positions
    to be retrieved and set in any coordinate space (PIXEL, WORLD, PHYSICAL).
    """

    def __init__(self,
                 metadata: OmicsMetadata,
                 coordinate_space: CoordinateSpace,
                 unit: str = "unknown"):
        """
        Initialize spatial omics layer.

        Args:
            metadata: Omics metadata
            coordinate_space: Native coordinate space for this data
            unit: Physical unit (μm, mm, pixels, etc.)
        """
        super().__init__(metadata)
        self.coordinate_space = coordinate_space
        self.unit = unit
        self.coordinate_system: Optional[CoordinateSystem] = None
        self.reference_images: List[ReferenceImage] = []

    def set_coordinate_system(self, coord_system: CoordinateSystem) -> None:
        """
        Set the coordinate system for this layer.

        Args:
            coord_system: CoordinateSystem to use
        """
        if coord_system.native_space != self.coordinate_space:
            raise ValueError(
                f"Coordinate system native space {coord_system.native_space} "
                f"does not match layer space {self.coordinate_space}"
            )
        self.coordinate_system = coord_system

    def add_reference_image(self, ref_image: ReferenceImage) -> None:
        """Add a reference image to this layer"""
        self.reference_images.append(ref_image)

    def get_positions(self, space: Optional[CoordinateSpace] = None) -> np.ndarray:
        """
        Get niche positions in specified coordinate space.

        Args:
            space: Target coordinate space (default: native space)

        Returns:
            Nx2 array of positions [[y1, x1], [y2, x2], ...]

        Raises:
            ValueError: If no coordinate system is set or transform not available
        """
        if not self.niches:
            return np.array([]).reshape(0, 2)

        # Get positions in native space
        native_positions = self.get_niche_positions()

        # If no specific space requested, return native positions
        if space is None or space == self.coordinate_space:
            return native_positions

        # Transform to requested space
        if self.coordinate_system is None:
            raise ValueError("No coordinate system set for this layer")

        return self.coordinate_system.transform(
            native_positions,
            self.coordinate_space,
            space
        )

    def set_positions(self, positions: np.ndarray,
                      space: CoordinateSpace) -> None:
        """
        Set niche positions from specified coordinate space.

        Args:
            positions: Nx2 array of positions
            space: Source coordinate space of the positions

        Raises:
            ValueError: If positions array size doesn't match niches
        """
        if len(positions) != len(self.niches):
            raise ValueError(
                f"Position array size {len(positions)} doesn't match "
                f"niche count {len(self.niches)}"
            )

        # Transform to native space if needed
        if space != self.coordinate_space:
            if self.coordinate_system is None:
                raise ValueError("No coordinate system set for this layer")

            native_positions = self.coordinate_system.transform(
                positions, space, self.coordinate_space
            )
        else:
            native_positions = positions

        # Update niche positions
        for i, niche in enumerate(self.niches):
            niche.position = native_positions[i]

    def get_bounds(self, space: Optional[CoordinateSpace] = None) -> Dict[str, float]:
        """
        Get bounding box of all niches in specified space.

        Args:
            space: Coordinate space (default: native space)

        Returns:
            Dictionary with min_x, max_x, min_y, max_y
        """
        positions = self.get_positions(space)

        if len(positions) == 0:
            return {'min_x': 0.0, 'max_x': 0.0, 'min_y': 0.0, 'max_y': 0.0}

        return {
            'min_y': float(np.min(positions[:, 0])),
            'max_y': float(np.max(positions[:, 0])),
            'min_x': float(np.min(positions[:, 1])),
            'max_x': float(np.max(positions[:, 1]))
        }

    def to_napari_layers(self) -> List[Tuple[Any, Dict[str, Any], str]]:
        """
        Convert to Napari layer specifications.

        Returns:
            List of (data, kwargs, layer_type) tuples for Napari
        """
        layers = []

        # Get Napari transform from coordinate system
        if self.coordinate_system:
            scale, translate, affine = self.coordinate_system.get_napari_transform()
        else:
            scale = np.array([1.0, 1.0])
            translate = np.array([0.0, 0.0])
            affine = np.eye(3)

        # Add reference images
        for i, ref_img in enumerate(self.reference_images):
            layer_name = f"{self.metadata.sample_id} Reference"
            if len(self.reference_images) > 1:
                layer_name += f" {i+1}"

            layers.append((
                ref_img.data,
                {
                    'name': layer_name,
                    'scale': scale,
                    'translate': translate,
                    'opacity': 0.7,
                    'colormap': 'gray',
                    'blending': 'translucent'
                },
                'image'
            ))

        # Add niches as points
        if self.niches:
            positions = self.get_positions(CoordinateSpace.WORLD)

            # Extract sizes if available
            sizes = []
            for niche in self.niches:
                if niche.area and 'width' in niche.area:
                    sizes.append(niche.area['width'])
                else:
                    sizes.append(50.0)  # Default size

            layers.append((
                positions,
                {
                    'name': f"{self.metadata.sample_id} Niches",
                    'size': sizes,
                    'face_color': 'cyan',
                    'border_color': 'white',
                    'border_width': 0.1,
                    'features': {'niche_id': [n.id for n in self.niches]},
                },
                'points'
            ))

        return layers

    def apply_transformation(self, transform_matrix: np.ndarray,
                            source_space: CoordinateSpace = CoordinateSpace.WORLD) -> None:
        """
        Apply a transformation to this layer.

        Updates the coordinate system to incorporate the transformation.

        Args:
            transform_matrix: 3x3 homogeneous transformation matrix
            source_space: The coordinate space where transformation is applied
        """
        if self.coordinate_system is None:
            raise ValueError("No coordinate system set")

        # Import here to avoid circular dependency
        from ..coordinates import CoordinateTransform

        # Get current transform from native to source space
        current_transform = self.coordinate_system.get_transform(
            self.coordinate_space, source_space
        )

        if current_transform is None:
            raise ValueError(
                f"No transform from {self.coordinate_space} to {source_space}"
            )

        # Compose with new transformation
        # The transformation is applied in source space
        new_affine = transform_matrix @ current_transform.affine_matrix

        # Create updated transform
        updated_transform = CoordinateTransform(
            from_space=self.coordinate_space,
            to_space=source_space,
            scale=current_transform.scale,  # Scale preserved
            translate=new_affine[:2, 2],     # Updated translation
            affine_matrix=new_affine
        )

        # Register the updated transform
        self.coordinate_system.register_transform(updated_transform)

    def validate(self) -> Tuple[bool, List[str]]:
        """
        Validate spatial omics data.

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []

        # Validate metadata
        if not self.metadata.sample_id:
            errors.append("Missing sample_id in metadata")

        # Validate coordinate system
        if self.coordinate_system is not None:
            is_valid, coord_errors = self.coordinate_system.validate()
            if not is_valid:
                errors.extend([f"Coordinate system: {e}" for e in coord_errors])
        else:
            errors.append("No coordinate system set")

        # Validate niches
        if not self.niches:
            errors.append("No niches defined")
        else:
            for i, niche in enumerate(self.niches):
                if niche.position is None or len(niche.position) < 2:
                    errors.append(f"Niche {i} ({niche.id}): invalid position")

        # Validate channels
        if not self.channels:
            errors.append("No channels defined")

        return len(errors) == 0, errors

    def __repr__(self) -> str:
        """String representation"""
        bounds = self.get_bounds()
        return (
            f"{self.__class__.__name__}(\n"
            f"  sample_id='{self.metadata.sample_id}',\n"
            f"  version='{self.metadata.version}',\n"
            f"  space={self.coordinate_space.value},\n"
            f"  unit='{self.unit}',\n"
            f"  channels={len(self.channels)},\n"
            f"  niches={len(self.niches)},\n"
            f"  bounds=[{bounds['min_x']:.1f}-{bounds['max_x']:.1f}, "
            f"{bounds['min_y']:.1f}-{bounds['max_y']:.1f}]\n"
            f")"
        )
