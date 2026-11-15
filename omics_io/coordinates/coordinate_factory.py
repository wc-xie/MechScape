"""
Coordinate System Factory

Creates CoordinateSystem objects from YAML configuration files.
Handles different omics types with their specific coordinate conventions.
"""

from typing import Dict, Any
import numpy as np

from .coordinate_system import (
    CoordinateSpace,
    CoordinateTransform,
    CoordinateSystem,
    create_simple_transform
)


class CoordinateFactory:
    """Factory for creating coordinate systems from configuration data"""

    @staticmethod
    def from_afm_yaml(config: Dict[str, Any]) -> CoordinateSystem:
        """
        Create coordinate system for AFM Mechanomics data.

        AFM data is in PHYSICAL space (micrometers) from stage positions.
        Reference images are in PIXEL space and need conversion to physical.

        Args:
            config: Mechanomics section from YAML file

        Returns:
            CoordinateSystem with PHYSICAL as native space
        """
        coord_sys = CoordinateSystem(native_space=CoordinateSpace.PHYSICAL)

        # AFM niches are directly in physical coordinates (μm)
        # So PHYSICAL -> WORLD is simple identity (both in μm)
        physical_to_world = CoordinateTransform(
            from_space=CoordinateSpace.PHYSICAL,
            to_space=CoordinateSpace.WORLD,
            scale=np.array([1.0, 1.0]),
            translate=np.array([0.0, 0.0]),
            affine_matrix=np.eye(3)
        )
        coord_sys.register_transform(physical_to_world)

        # If reference image exists, create PIXEL -> PHYSICAL transform
        if 'reference_image' in config:
            ref_img = config['reference_image']

            # Extract calibration parameters
            pixel_to_um = ref_img['calibration']['pixel_to_um_ratio']
            origin_x = ref_img['coordinate_origin_um']['x']
            origin_y = ref_img['coordinate_origin_um']['y']

            # PIXEL -> PHYSICAL transform for reference image
            # Napari uses [y, x] ordering, so:
            # physical_y = pixel_y * pixel_to_um + origin_y
            # physical_x = pixel_x * pixel_to_um + origin_x
            pixel_to_physical = CoordinateTransform(
                from_space=CoordinateSpace.PIXEL,
                to_space=CoordinateSpace.PHYSICAL,
                scale=np.array([pixel_to_um, pixel_to_um]),
                translate=np.array([origin_x, origin_y]),
                affine_matrix=np.array([
                    [pixel_to_um, 0.0, origin_x],
                    [0.0, pixel_to_um, origin_y],
                    [0.0, 0.0, 1.0]
                ])
            )
            coord_sys.register_transform(pixel_to_physical)

        return coord_sys

    @staticmethod
    def from_st_yaml(config: Dict[str, Any]) -> CoordinateSystem:
        """
        Create coordinate system for Spatial Transcriptomics data.

        ST data is in PIXEL coordinates from imaging.
        Positions are relative to capture slide image.

        Args:
            config: SpatialTranscriptomics section from YAML file

        Returns:
            CoordinateSystem with PIXEL as native space
        """
        coord_sys = CoordinateSystem(native_space=CoordinateSpace.PIXEL)

        # ST spots are in pixel coordinates
        # PIXEL -> WORLD could apply scaling if needed
        # For now, using direct mapping (1 pixel = 1 world unit)

        scaling_factor = 1.0
        offset = np.array([0.0, 0.0])

        # Check if registration info exists with transformation
        if 'registration' in config:
            reg = config['registration']

            # Extract scale if available and not 'unknown'
            if 'transformation' in reg and 'scale' in reg['transformation']:
                scale_info = reg['transformation']['scale']
                if isinstance(scale_info, list) and len(scale_info) == 2:
                    # Check if values are numeric (not 'unknown')
                    if isinstance(scale_info[0], (int, float)):
                        scaling_factor = scale_info[0]  # Assume isotropic

            # Extract translate if available and not 'unknown'
            if 'transformation' in reg and 'translate' in reg['transformation']:
                trans_info = reg['transformation']['translate']
                if isinstance(trans_info, list) and len(trans_info) == 2:
                    # Check if values are numeric (not 'unknown')
                    if isinstance(trans_info[0], (int, float)) and isinstance(trans_info[1], (int, float)):
                        offset = np.array([trans_info[0], trans_info[1]])  # [x, y]

        pixel_to_world = CoordinateTransform(
            from_space=CoordinateSpace.PIXEL,
            to_space=CoordinateSpace.WORLD,
            scale=np.array([scaling_factor, scaling_factor]),
            translate=offset,
            affine_matrix=np.array([
                [scaling_factor, 0.0, offset[0]],
                [0.0, scaling_factor, offset[1]],
                [0.0, 0.0, 1.0]
            ])
        )
        coord_sys.register_transform(pixel_to_world)

        return coord_sys

    @staticmethod
    def from_metabolomics_yaml(config: Dict[str, Any]) -> CoordinateSystem:
        """
        Create coordinate system for Spatial Metabolomics data.

        Metabolomics data (MALDI, DESI, etc.) is typically in PHYSICAL space (micrometers).
        Spots have absolute positions from the instrument stage.

        Args:
            config: SpatialMetabolomics section from YAML file

        Returns:
            CoordinateSystem with PHYSICAL as native space
        """
        coord_sys = CoordinateSystem(native_space=CoordinateSpace.PHYSICAL)

        # Default scaling and offset
        scaling_factor = 1.0
        offset = np.array([0.0, 0.0])

        # Check for registration/transformation info
        if 'registration' in config:
            reg = config['registration']
            if 'transformation' in reg:
                trans = reg['transformation']

                # Extract scale if available and numeric
                if 'scale' in trans:
                    scale_info = trans['scale']
                    if isinstance(scale_info, list) and len(scale_info) >= 2:
                        if isinstance(scale_info[0], (int, float)) and scale_info[0] != 'unknown':
                            scaling_factor = scale_info[0]

                # Extract translate if available and numeric
                if 'translate' in trans:
                    trans_info = trans['translate']
                    if isinstance(trans_info, list) and len(trans_info) >= 2:
                        if (isinstance(trans_info[0], (int, float)) and
                            isinstance(trans_info[1], (int, float)) and
                            trans_info[0] != 'unknown'):
                            offset = np.array([trans_info[0], trans_info[1]])

        # Check for spatial bounds to adjust offset if needed
        if 'niches_properties' in config and 'spatial_bounds' in config['niches_properties']:
            bounds = config['niches_properties']['spatial_bounds']
            # Could use bounds to establish offset if needed

        # PHYSICAL -> WORLD transform (metabolomics positions are already physical)
        physical_to_world = CoordinateTransform(
            from_space=CoordinateSpace.PHYSICAL,
            to_space=CoordinateSpace.WORLD,
            scale=np.array([scaling_factor, scaling_factor]),
            translate=offset,
            affine_matrix=np.array([
                [scaling_factor, 0.0, offset[0]],
                [0.0, scaling_factor, offset[1]],
                [0.0, 0.0, 1.0]
            ])
        )
        coord_sys.register_transform(physical_to_world)

        return coord_sys

    @staticmethod
    def from_multiplexif_yaml(config: Dict[str, Any]) -> "CoordinateSystem":
        """
        Create coordinate system for Multiplex IF whole-slide image data.

        MultiplexIF data is natively in PIXEL space.  The MPP (micrometers-per-
        pixel) value from the reference_image calibration section is used to
        define the PIXEL → WORLD transform so that world coordinates are in
        physical micrometers.

        Args:
            config: MultiplexIF section from the OmicsLayer YAML file

        Returns:
            CoordinateSystem with PIXEL as native space
        """
        coord_sys = CoordinateSystem(native_space=CoordinateSpace.PIXEL)

        # Resolve MPP from calibration block (prefer 'mpp', fall back to
        # 'pixel_to_um_ratio'; default to 1.0 if unavailable or non-numeric).
        mpp: float = 1.0
        ref = config.get("reference_image", {})
        calib = ref.get("calibration", {})
        raw = calib.get("mpp", calib.get("pixel_to_um_ratio", 1.0))
        if isinstance(raw, (int, float)) and raw != "unknown":
            mpp = float(raw)

        # PIXEL → WORLD: scale each axis by MPP so world coords are in μm.
        pixel_to_world = CoordinateTransform(
            from_space=CoordinateSpace.PIXEL,
            to_space=CoordinateSpace.WORLD,
            scale=np.array([mpp, mpp]),
            translate=np.array([0.0, 0.0]),
            affine_matrix=np.array([
                [mpp, 0.0, 0.0],
                [0.0, mpp, 0.0],
                [0.0, 0.0, 1.0],
            ]),
        )
        coord_sys.register_transform(pixel_to_world)

        return coord_sys

    @staticmethod
    def from_generic_config(config: Dict[str, Any],
                           native_space: CoordinateSpace,
                           scale: tuple = (1.0, 1.0),
                           translate: tuple = (0.0, 0.0),
                           unit: str = "unknown") -> CoordinateSystem:
        """
        Create a generic coordinate system for future omics types.

        Args:
            config: Configuration dictionary
            native_space: Native coordinate space for this data
            scale: (sy, sx) scaling factors to world space
            translate: (ty, tx) translation to world space
            unit: Physical unit (μm, mm, etc.)

        Returns:
            CoordinateSystem configured for generic omics data
        """
        coord_sys = CoordinateSystem(native_space=native_space)

        # Create transform to WORLD space
        if native_space != CoordinateSpace.WORLD:
            to_world = create_simple_transform(
                from_space=native_space,
                to_space=CoordinateSpace.WORLD,
                scale=scale,
                translate=translate,
                rotation=0.0
            )
            coord_sys.register_transform(to_world)

        return coord_sys

    @staticmethod
    def create_from_napari_layer(layer, native_space: CoordinateSpace) -> CoordinateSystem:
        """
        Create coordinate system from existing Napari layer parameters.

        Useful for maintaining backward compatibility with existing code.

        Args:
            layer: Napari layer object with scale, translate, affine
            native_space: The native coordinate space of the layer data

        Returns:
            CoordinateSystem matching the layer's transformation
        """
        coord_sys = CoordinateSystem(native_space=native_space)

        # Extract transformation from layer
        scale = np.array(layer.scale)
        translate = np.array(layer.translate)
        affine = np.array(layer.affine.affine_matrix)

        # Create transform to WORLD
        if native_space != CoordinateSpace.WORLD:
            to_world = CoordinateTransform(
                from_space=native_space,
                to_space=CoordinateSpace.WORLD,
                scale=scale,
                translate=translate,
                affine_matrix=affine
            )
            coord_sys.register_transform(to_world)

        return coord_sys


def validate_coordinate_factory():
    """
    Validate coordinate factory with test configurations.

    This function tests that coordinate systems created from typical
    YAML configurations are valid and consistent.
    """
    # Test AFM configuration
    afm_config = {
        'reference_image': {
            'calibration': {
                'pixel_to_um_ratio': 3.337976
            },
            'coordinate_origin_um': {
                'x': 2166.70,
                'y': -9126.74
            }
        }
    }

    afm_coord_sys = CoordinateFactory.from_afm_yaml(afm_config)
    is_valid, errors = afm_coord_sys.validate()

    if not is_valid:
        print("AFM Coordinate System Validation Failed:")
        for error in errors:
            print(f"  - {error}")
        return False

    # Test ST configuration
    st_config = {
        'registration': {
            'transformation': {
                'scale': [1.0, 1.0],
                'translate': [0.0, 0.0]
            }
        }
    }

    st_coord_sys = CoordinateFactory.from_st_yaml(st_config)
    is_valid, errors = st_coord_sys.validate()

    if not is_valid:
        print("ST Coordinate System Validation Failed:")
        for error in errors:
            print(f"  - {error}")
        return False

    print("All coordinate system validations passed!")
    return True


if __name__ == "__main__":
    # Run validation when module is executed directly
    validate_coordinate_factory()
