"""
Spatial Metabolomics Loader Plugin

Loads and saves spatial metabolomics data (MALDI imaging, etc.) with proper coordinate management.
"""

from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Optional
import yaml
import numpy as np

from ..base import (
    SpatialOmicsLayer,
    OmicsMetadata,
    Channel,
    Niche,
    ReferenceImage
)
from ..coordinates import (
    CoordinateSpace,
    CoordinateFactory
)
from ..plugins import OmicsLoaderPlugin


class SpatialMetabolomicsLayer(SpatialOmicsLayer):
    """
    Spatial Metabolomics data layer.

    Native coordinate space is PHYSICAL (micrometers from instrument stage).
    Supports MALDI imaging, DESI, and other mass spectrometry-based spatial metabolomics.
    """

    def __init__(self):
        """Initialize spatial metabolomics layer"""
        super().__init__(
            metadata=OmicsMetadata(
                version="1.0",
                description="",
                sample_id="",
                created_at=datetime.now(),
                modified_at=datetime.now(),
                metadata={}
            ),
            coordinate_space=CoordinateSpace.PHYSICAL,
            unit="um"
        )
        self.spatial_bounds: Dict[str, Any] = {}
        self.niches_properties: Dict[str, Any] = {}
        self.registration_info: Dict[str, Any] = {}

    def load_from_yaml(self, yaml_path: Path) -> None:
        """
        Load spatial metabolomics data from YAML.

        Args:
            yaml_path: Path to YAML configuration file
        """
        yaml_path = Path(yaml_path)
        base_path = yaml_path.parent

        with open(yaml_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        metab_config = config.get('SpatialMetabolomics', {})

        # Load metadata
        self.metadata.version = str(metab_config.get('version', '1.0'))
        self.metadata.description = metab_config.get('description', '')
        self.metadata.sample_id = yaml_path.stem
        self.metadata.metadata = {
            'source_file': str(yaml_path)
        }

        # Store niches properties
        self.niches_properties = metab_config.get('niches_properties', {})

        # Store spatial bounds
        if 'niches_properties' in metab_config and 'spatial_bounds' in metab_config['niches_properties']:
            self.spatial_bounds = metab_config['niches_properties']['spatial_bounds']

        # Create coordinate system
        self.coordinate_system = CoordinateFactory.from_metabolomics_yaml(metab_config)

        # Load channels
        for ch_config in metab_config.get('channels', []):
            channel = Channel.from_dict(ch_config)
            self.add_channel(channel)

        # Load reference images if available
        if 'reference_image' in metab_config:
            ref_config = metab_config['reference_image']
            img_path = base_path / ref_config.get('relative_image_path', '')

            if img_path.exists():
                try:
                    from PIL import Image
                    img_data = np.array(Image.open(img_path))
                    ref_img = ReferenceImage(
                        data=img_data,
                        path=img_path,
                        calibration=ref_config.get('calibration', {}),
                        metadata=ref_config
                    )
                    self.add_reference_image(ref_img)
                    print(f"  Loaded reference image: {img_path.name}")
                except Exception as e:
                    print(f"  Warning: Could not load image {img_path}: {e}")

        # Load niches (spots/pixels)
        for niche_config in metab_config.get('niches', []):
            niche = Niche.from_dict(niche_config)
            self.add_niche(niche)

        print(f"  Loaded {len(self.niches)} spots, {len(self.channels)} channels")

    def save_to_yaml(self, yaml_path: Path) -> None:
        """
        Save spatial metabolomics data to YAML.

        Args:
            yaml_path: Output path for YAML file
        """
        yaml_path = Path(yaml_path)

        # Build configuration
        config = {
            'SpatialMetabolomics': {
                'version': self.metadata.version,
                'description': self.metadata.description,
                'channels': [ch.to_dict() for ch in self.channels.values()],
                'niches_properties': self.niches_properties,
                'niches': [niche.to_dict() for niche in self.niches]
            }
        }

        # Add registration info if available
        if hasattr(self, 'registration_info') and self.registration_info:
            config['SpatialMetabolomics']['registration'] = self.registration_info

        # Save to YAML
        with open(yaml_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)

        print(f"Saved spatial metabolomics data to {yaml_path}")

    def to_napari_layers(self) -> List[tuple]:
        """
        Convert to Napari layers with proper transforms.

        Returns:
            List of (data, kwargs, layer_type) tuples
        """
        layers = []

        if not self.niches:
            return layers

        # Get positions - metabolomics spots are already in physical coordinates
        positions = self.get_positions(CoordinateSpace.WORLD)

        # Default spot size (adjust based on instrument resolution)
        spot_size = 50.0  # Default MALDI spot diameter in um

        # Try to get spot size from niches_properties or individual niches
        if self.niches:
            first_niche = self.niches[0]
            if first_niche.area and 'width' in first_niche.area:
                width = first_niche.area['width']
                if width != 'unknown' and isinstance(width, (int, float)):
                    spot_size = width

        # Create points layer for metabolomics spots
        layers.append((
            positions,
            {
                'name': 'Metabolomics Spots',
                'face_color': 'green',
                'border_color': 'white',
                'size': spot_size,
                'border_width': 0.1,
                'opacity': 0.7,
                'features': {'niche_id': [n.id for n in self.niches]},
            },
            'points'
        ))

        # Add reference images if available
        for i, ref_img in enumerate(self.reference_images):
            layer_name = f"Metabolomics Reference"
            if len(self.reference_images) > 1:
                layer_name += f" {i+1}"

            # Get transform from coordinate system
            if self.coordinate_system:
                scale, translate, affine = self.coordinate_system.get_napari_transform()
            else:
                scale = np.array([1.0, 1.0])
                translate = np.array([0.0, 0.0])
                affine = np.eye(3)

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

        return layers

    def get_mz_range(self) -> Optional[tuple]:
        """Get m/z range if available from metadata"""
        for niche in self.niches:
            if 'mz_range' in niche.metadata:
                return niche.metadata['mz_range']
        return None

    def get_spots_by_region(self, x_range: tuple, y_range: tuple) -> List[Niche]:
        """
        Get spots within a spatial region.

        Args:
            x_range: (min_x, max_x) in physical coordinates
            y_range: (min_y, max_y) in physical coordinates

        Returns:
            List of Niche objects within the region
        """
        selected_spots = []
        for niche in self.niches:
            pos = niche.position
            if pos is not None:
                x, y = pos[1], pos[0]  # position is [y, x]
                if x_range[0] <= x <= x_range[1] and y_range[0] <= y <= y_range[1]:
                    selected_spots.append(niche)
        return selected_spots

    def validate(self) -> tuple:
        """
        Validate spatial metabolomics data.

        More lenient validation for metabolomics data which often has 'unknown' values.

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []
        warnings = []

        # Check basic requirements
        if not self.metadata.sample_id:
            warnings.append("Missing sample_id in metadata")

        # Validate coordinate system (lenient)
        if self.coordinate_system is None:
            warnings.append("No coordinate system set - using defaults")

        # Validate niches
        if not self.niches:
            errors.append("No niches/spots defined")
        else:
            invalid_positions = 0
            for niche in self.niches:
                if niche.position is None or len(niche.position) < 2:
                    invalid_positions += 1
            if invalid_positions > 0:
                warnings.append(f"{invalid_positions} niches have invalid positions")

        # Channels are optional for metabolomics (may be defined elsewhere)
        if not self.channels:
            warnings.append("No channels defined (may be defined in data files)")

        # Print warnings but don't fail validation
        for warning in warnings:
            print(f"  [INFO] {warning}")

        return len(errors) == 0, errors


class MetabolomicsLoaderPlugin(OmicsLoaderPlugin):
    """
    Plugin for loading Spatial Metabolomics data.

    Handles YAML files with 'SpatialMetabolomics' top-level key.
    Supports MALDI imaging, DESI, and other spatial MS techniques.
    """

    @property
    def omics_type(self) -> str:
        return "SpatialMetabolomics"

    @property
    def display_name(self) -> str:
        return "Spatial Metabolomics"

    @property
    def supported_versions(self) -> List[str]:
        return ["1.0", "0.1"]

    def detect(self, config: Dict) -> bool:
        """Detect if config is spatial metabolomics data"""
        return 'SpatialMetabolomics' in config

    def load(self, yaml_path: Path) -> SpatialMetabolomicsLayer:
        """
        Load spatial metabolomics data from YAML.

        Args:
            yaml_path: Path to YAML file

        Returns:
            Loaded SpatialMetabolomicsLayer

        Raises:
            ValueError: If file format is invalid
        """
        yaml_path = Path(yaml_path)

        if not yaml_path.exists():
            raise FileNotFoundError(f"File not found: {yaml_path}")

        layer = SpatialMetabolomicsLayer()

        try:
            layer.load_from_yaml(yaml_path)
        except Exception as e:
            raise ValueError(f"Failed to load spatial metabolomics data: {e}")

        # Validate
        is_valid, errors = layer.validate()
        if not is_valid:
            print(f"Warning: Validation errors in {yaml_path.name}:")
            for error in errors:
                print(f"  - {error}")

        return layer

    def save(self, layer: SpatialMetabolomicsLayer, yaml_path: Path) -> None:
        """
        Save spatial metabolomics data to YAML.

        Args:
            layer: SpatialMetabolomicsLayer to save
            yaml_path: Output path

        Raises:
            ValueError: If layer is invalid
        """
        # Validate before saving
        is_valid, errors = layer.validate()
        if not is_valid:
            raise ValueError(f"Cannot save invalid layer: {errors}")

        layer.save_to_yaml(yaml_path)
