"""
Coordinate System Management

Provides explicit coordinate space handling for spatial omics data.
Eliminates confusion between pixel, world, and physical coordinates.

Key concepts:
- PIXEL: Raw image pixel coordinates [row, col] = [y, x]
- WORLD: Napari world coordinates after scale/translate
- PHYSICAL: Real-world units (micrometers, millimeters)
"""

from enum import Enum
from dataclasses import dataclass, field
from typing import Dict, Tuple, List, Optional
import numpy as np


class CoordinateSpace(Enum):
    """Coordinate space types"""
    PIXEL = "pixel"        # Raw image pixels [y, x]
    WORLD = "world"        # Napari world coordinates (after scale/translate)
    PHYSICAL = "physical"  # Real-world units (μm, mm, etc.)


@dataclass
class CoordinateTransform:
    """
    Single coordinate transformation between two spaces.

    Applies transformation as: world = affine_matrix @ [coords; 1]
    Where affine_matrix incorporates scale and translate.
    """
    from_space: CoordinateSpace
    to_space: CoordinateSpace
    scale: np.ndarray  # [sy, sx] for 2D
    translate: np.ndarray  # [ty, tx] for 2D
    affine_matrix: np.ndarray  # Full 3x3 homogeneous transform

    def __post_init__(self):
        """Validate transform parameters"""
        self.scale = np.asarray(self.scale, dtype=np.float64)
        self.translate = np.asarray(self.translate, dtype=np.float64)
        self.affine_matrix = np.asarray(self.affine_matrix, dtype=np.float64)

        if self.affine_matrix.shape != (3, 3):
            raise ValueError(f"Affine matrix must be 3x3, got {self.affine_matrix.shape}")

    def apply(self, coords: np.ndarray) -> np.ndarray:
        """
        Apply transformation to coordinates.

        Args:
            coords: Nx2 array of coordinates [[y1, x1], [y2, x2], ...]

        Returns:
            Transformed Nx2 coordinates
        """
        if len(coords) == 0:
            return coords.copy()

        # Ensure 2D array
        coords = np.atleast_2d(coords)

        # Convert to homogeneous coordinates [y, x, 1]
        ones = np.ones((len(coords), 1))
        homogeneous = np.hstack([coords, ones])

        # Apply transformation
        transformed = (self.affine_matrix @ homogeneous.T).T

        # Return without homogeneous coordinate
        return transformed[:, :2]

    def inverse(self) -> 'CoordinateTransform':
        """
        Return inverse transformation.

        Returns:
            CoordinateTransform from to_space back to from_space
        """
        inv_matrix = np.linalg.inv(self.affine_matrix)

        # Extract scale and translate from inverse matrix
        inv_scale = np.array([inv_matrix[0, 0], inv_matrix[1, 1]])
        inv_translate = inv_matrix[:2, 2]

        return CoordinateTransform(
            from_space=self.to_space,
            to_space=self.from_space,
            scale=inv_scale,
            translate=inv_translate,
            affine_matrix=inv_matrix
        )

    def compose(self, other: 'CoordinateTransform') -> 'CoordinateTransform':
        """
        Compose this transform with another.

        Args:
            other: Transform to apply after this one

        Returns:
            Combined transform from self.from_space to other.to_space
        """
        if self.to_space != other.from_space:
            raise ValueError(
                f"Cannot compose: {self.to_space} != {other.from_space}"
            )

        # Matrix multiplication for composition
        composed_matrix = other.affine_matrix @ self.affine_matrix

        # Combined scale is product of scales
        composed_scale = self.scale * other.scale

        # Combined translate is more complex due to scaling
        composed_translate = (
            other.scale * self.translate + other.translate
        )

        return CoordinateTransform(
            from_space=self.from_space,
            to_space=other.to_space,
            scale=composed_scale,
            translate=composed_translate,
            affine_matrix=composed_matrix
        )


class CoordinateSystem:
    """
    Manages transformations between coordinate spaces.

    Maintains a graph of coordinate transformations and provides
    automatic conversion between any registered spaces.
    """

    def __init__(self, native_space: CoordinateSpace):
        """
        Initialize coordinate system.

        Args:
            native_space: The native coordinate space for this data
        """
        self.native_space = native_space
        self.transforms: Dict[Tuple[CoordinateSpace, CoordinateSpace],
                             CoordinateTransform] = {}

    def register_transform(self, transform: CoordinateTransform) -> None:
        """
        Register a coordinate transformation.

        Automatically registers the inverse transformation as well.

        Args:
            transform: Transformation to register
        """
        key = (transform.from_space, transform.to_space)
        self.transforms[key] = transform

        # Auto-register inverse
        inv_key = (transform.to_space, transform.from_space)
        if inv_key not in self.transforms:
            self.transforms[inv_key] = transform.inverse()

    def has_transform(self, from_space: CoordinateSpace,
                     to_space: CoordinateSpace) -> bool:
        """Check if transform exists between spaces"""
        return (from_space, to_space) in self.transforms

    def get_transform(self, from_space: CoordinateSpace,
                     to_space: CoordinateSpace) -> Optional[CoordinateTransform]:
        """Get transformation between spaces, or None if not found"""
        return self.transforms.get((from_space, to_space))

    def transform(self, coords: np.ndarray,
                  from_space: CoordinateSpace,
                  to_space: CoordinateSpace) -> np.ndarray:
        """
        Transform coordinates between spaces.

        Args:
            coords: Nx2 array of coordinates
            from_space: Source coordinate space
            to_space: Target coordinate space

        Returns:
            Transformed coordinates

        Raises:
            ValueError: If no transform path exists
        """
        # Identity transform
        if from_space == to_space:
            return coords.copy()

        # Direct transform
        key = (from_space, to_space)
        if key in self.transforms:
            return self.transforms[key].apply(coords)

        # Try to find path through intermediate spaces
        # Simple two-hop search (could be extended to full graph search)
        for intermediate in CoordinateSpace:
            key1 = (from_space, intermediate)
            key2 = (intermediate, to_space)

            if key1 in self.transforms and key2 in self.transforms:
                # Found a path!
                intermediate_coords = self.transforms[key1].apply(coords)
                return self.transforms[key2].apply(intermediate_coords)

        # No path found
        raise ValueError(
            f"No transform path from {from_space} to {to_space}. "
            f"Available transforms: {list(self.transforms.keys())}"
        )

    def get_napari_transform(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Get Napari-compatible transform parameters.

        Napari applies transformations as: world = affine @ (scale * pixel + translate)

        Returns:
            Tuple of (scale, translate, affine) for Napari layers
            scale: [sy, sx] per-axis scaling
            translate: [ty, tx] origin offset
            affine: 3x3 affine matrix (usually identity after scale/translate)
        """
        if self.native_space == CoordinateSpace.WORLD:
            # Already in world space, no transform needed
            return (np.array([1.0, 1.0]),
                   np.array([0.0, 0.0]),
                   np.eye(3))

        # Get transform from native to world space
        if self.has_transform(self.native_space, CoordinateSpace.WORLD):
            transform = self.get_transform(self.native_space, CoordinateSpace.WORLD)
            return (transform.scale, transform.translate, transform.affine_matrix)

        # No transform to world space, return identity
        return (np.array([1.0, 1.0]),
               np.array([0.0, 0.0]),
               np.eye(3))

    def validate(self) -> Tuple[bool, List[str]]:
        """
        Validate coordinate system consistency.

        Checks:
        - All transforms have inverses
        - Round-trip transformations are accurate
        - No contradictory transforms

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []

        # Check for missing inverses
        for (from_s, to_s), transform in list(self.transforms.items()):
            inv_key = (to_s, from_s)
            if inv_key not in self.transforms:
                errors.append(f"Missing inverse for {from_s} -> {to_s}")

        # Check round-trip accuracy
        test_coords = np.array([
            [0.0, 0.0],
            [100.0, 100.0],
            [50.0, 75.0],
            [-10.0, 20.0]
        ])

        for (from_s, to_s), transform in self.transforms.items():
            inv_key = (to_s, from_s)
            if inv_key in self.transforms:
                inv_transform = self.transforms[inv_key]

                # Forward then inverse
                forward = transform.apply(test_coords)
                roundtrip = inv_transform.apply(forward)

                if not np.allclose(test_coords, roundtrip, atol=1e-6):
                    max_error = np.max(np.abs(test_coords - roundtrip))
                    errors.append(
                        f"Round-trip failed for {from_s} <-> {to_s}: "
                        f"max error = {max_error:.2e}"
                    )

        # Check for contradictory paths
        # If A->B->C and A->C both exist, they should give same result
        spaces = list(set(s for (s1, s2) in self.transforms.keys()
                         for s in (s1, s2)))

        for space_a in spaces:
            for space_b in spaces:
                if space_a == space_b:
                    continue

                # Try direct path
                direct_key = (space_a, space_b)
                if direct_key not in self.transforms:
                    continue

                direct_result = self.transforms[direct_key].apply(test_coords)

                # Try indirect paths through third space
                for space_c in spaces:
                    if space_c in (space_a, space_b):
                        continue

                    key1 = (space_a, space_c)
                    key2 = (space_c, space_b)

                    if key1 in self.transforms and key2 in self.transforms:
                        indirect = self.transforms[key1].apply(test_coords)
                        indirect_result = self.transforms[key2].apply(indirect)

                        if not np.allclose(direct_result, indirect_result, atol=1e-6):
                            max_error = np.max(np.abs(direct_result - indirect_result))
                            errors.append(
                                f"Contradictory paths: {space_a}->{space_b} vs "
                                f"{space_a}->{space_c}->{space_b}: "
                                f"max error = {max_error:.2e}"
                            )

        return len(errors) == 0, errors

    def __repr__(self) -> str:
        """String representation"""
        transforms_str = "\n  ".join(
            f"{from_s.value} -> {to_s.value}"
            for (from_s, to_s) in sorted(self.transforms.keys())
        )
        return (
            f"CoordinateSystem(\n"
            f"  native_space={self.native_space.value},\n"
            f"  transforms=[\n  {transforms_str}\n  ]\n"
            f")"
        )


def create_identity_transform(space: CoordinateSpace) -> CoordinateTransform:
    """
    Create identity transformation for a space.

    Args:
        space: Coordinate space

    Returns:
        Identity transform (from space to itself)
    """
    return CoordinateTransform(
        from_space=space,
        to_space=space,
        scale=np.array([1.0, 1.0]),
        translate=np.array([0.0, 0.0]),
        affine_matrix=np.eye(3)
    )


def create_simple_transform(from_space: CoordinateSpace,
                           to_space: CoordinateSpace,
                           scale: Tuple[float, float] = (1.0, 1.0),
                           translate: Tuple[float, float] = (0.0, 0.0),
                           rotation: float = 0.0) -> CoordinateTransform:
    """
    Create a simple transformation with scale, translate, and rotation.

    Args:
        from_space: Source coordinate space
        to_space: Target coordinate space
        scale: (sy, sx) scaling factors
        translate: (ty, tx) translation
        rotation: Rotation angle in radians (counterclockwise)

    Returns:
        CoordinateTransform object
    """
    sy, sx = scale
    ty, tx = translate

    # Build affine matrix with rotation
    cos_r = np.cos(rotation)
    sin_r = np.sin(rotation)

    # Scale, rotate, then translate
    affine_matrix = np.array([
        [sy * cos_r, -sy * sin_r, ty],
        [sx * sin_r,  sx * cos_r, tx],
        [0.0, 0.0, 1.0]
    ])

    return CoordinateTransform(
        from_space=from_space,
        to_space=to_space,
        scale=np.array([sy, sx]),
        translate=np.array([ty, tx]),
        affine_matrix=affine_matrix
    )
