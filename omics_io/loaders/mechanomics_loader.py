"""
Mechanomics (AFM) Loader Plugin

Loads and saves AFM mechanomics data with proper coordinate management.
"""

from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Optional
import yaml
import numpy as np
from PIL import Image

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


class MechanomicsLayer(SpatialOmicsLayer):
    """
    AFM Mechanomics data layer.

    Native coordinate space is PHYSICAL (micrometers from AFM stage).
    """

    def __init__(self):
        """Initialize mechanomics layer"""
        super().__init__(
            metadata=OmicsMetadata(
                version="0.1",
                description="",
                sample_id="",
                created_at=datetime.now(),
                modified_at=datetime.now(),
                metadata={}
            ),
            coordinate_space=CoordinateSpace.PHYSICAL,
            unit="μm"
        )

    def load_from_yaml(self, yaml_path: Path) -> None:
        """
        Load mechanomics data from YAML.

        Args:
            yaml_path: Path to YAML configuration file
        """
        yaml_path = Path(yaml_path)
        base_path = yaml_path.parent

        with open(yaml_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        mech_config = config.get('Mechanomics', {})

        # Load metadata
        self.metadata.version = mech_config.get('version', '0.1')
        self.metadata.description = mech_config.get('description', '')
        self.metadata.sample_id = yaml_path.stem
        self.metadata.metadata = {
            'source_file': str(yaml_path)
        }

        # Create coordinate system
        self.coordinate_system = CoordinateFactory.from_afm_yaml(mech_config)

        # Load channels
        for ch_config in mech_config.get('channels', []):
            channel = Channel.from_dict(ch_config)
            self.add_channel(channel)

        # Load reference images
        if 'reference_image' in mech_config:
            ref_config = mech_config['reference_image']
            img_path = base_path / ref_config['relative_image_path']

            if img_path.exists():
                try:
                    img_data = np.array(Image.open(img_path))
                    ref_img = ReferenceImage(
                        data=img_data,
                        path=img_path,
                        calibration=ref_config.get('calibration', {}),
                        metadata=ref_config
                    )
                    self.add_reference_image(ref_img)
                    print(f"  ✓ Loaded reference image: {img_path.name}")
                except Exception as e:
                    print(f"  ⚠ Warning: Could not load image {img_path}: {e}")
            else:
                print(f"  ⚠ Warning: Reference image not found: {img_path}")

        # Load niches
        for niche_config in mech_config.get('niches', []):
            niche = Niche.from_dict(niche_config)
            self.add_niche(niche)

        print(f"  ✓ Loaded {len(self.niches)} niches, {len(self.channels)} channels")

    def save_to_yaml(self, yaml_path: Path) -> None:
        """
        Save mechanomics data to YAML.

        Args:
            yaml_path: Output path for YAML file
        """
        yaml_path = Path(yaml_path)

        # Build configuration
        config = {
            'Mechanomics': {
                'version': self.metadata.version,
                'description': self.metadata.description,
                'channels': [ch.to_dict() for ch in self.channels.values()],
                'niches': [niche.to_dict() for niche in self.niches]
            }
        }

        # Add reference image info if available
        if self.reference_images:
            ref_img = self.reference_images[0]
            config['Mechanomics']['reference_image'] = ref_img.metadata

        # Save to YAML
        with open(yaml_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)

        print(f"✓ Saved mechanomics data to {yaml_path}")

    def to_napari_layers(self) -> List[tuple]:
        """
        Convert to Napari layers with proper transforms.

        Returns:
            List of (data, kwargs, layer_type) tuples
        """
        layers = []

        # Get Napari transform
        if self.coordinate_system:
            scale, translate, affine = self.coordinate_system.get_napari_transform()
        else:
            scale = np.array([1.0, 1.0])
            translate = np.array([0.0, 0.0])
            affine = np.eye(3)

        # Add reference images
        for i, ref_img in enumerate(self.reference_images):
            layer_name = f"AFM Reference"
            if len(self.reference_images) > 1:
                layer_name += f" {i+1}"

            # For AFM, the reference image is in PIXEL space
            # We need to apply the PIXEL->PHYSICAL transform
            if self.coordinate_system:
                img_scale, img_translate, img_affine = \
                    self.coordinate_system.get_napari_transform()

                # Get pixel to physical transform
                pixel_to_phys = self.coordinate_system.get_transform(
                    CoordinateSpace.PIXEL, CoordinateSpace.PHYSICAL
                )

                if pixel_to_phys:
                    img_scale = pixel_to_phys.scale
                    img_translate = pixel_to_phys.translate

            # Override with saved registration parameters if they exist
            if ref_img.metadata:
                # Check for translate
                if 'translate' in ref_img.metadata:
                    img_translate = np.array(ref_img.metadata['translate'])
                    print(f"  ✓ Applied saved translate: {img_translate}")

                # Check for scale
                if 'scale' in ref_img.metadata:
                    img_scale = np.array(ref_img.metadata['scale'])
                    print(f"  ✓ Applied saved scale: {img_scale}")

                # Check for affine
                if 'affine' in ref_img.metadata:
                    img_affine = np.array(ref_img.metadata['affine'])
                    print(f"  ✓ Applied saved affine transform")

            layers.append((
                ref_img.data,
                {
                    'name': layer_name,
                    'scale': img_scale,
                    'translate': img_translate,
                    'affine': img_affine,
                    'opacity': 0.7,
                    'colormap': 'gray',
                    'blending': 'translucent'
                },
                'image'
            ))

        # Add niches as points
        if self.niches:
            # Check if reference image has saved transforms (indicating registration was applied)
            has_saved_transform = False
            if self.reference_images and self.reference_images[0].metadata:
                ref_metadata = self.reference_images[0].metadata
                has_saved_transform = ('translate' in ref_metadata or
                                      'affine' in ref_metadata)

            # If transforms were saved, niches coordinates are already in registered positions
            # Otherwise, use normal coordinate transformation
            if has_saved_transform:
                # Use niches positions directly (they're already transformed)
                # Note: position is stored as numpy array [y, x]
                positions = np.array([n.position for n in self.niches])
                print(f"  ✓ Using saved niche positions (registered)")
            else:
                # Get positions in WORLD space for Napari (apply normal transform)
                positions = self.get_positions(CoordinateSpace.WORLD)

            # Extract sizes
            sizes = []
            for niche in self.niches:
                if niche.area and 'width' in niche.area:
                    sizes.append(niche.area['width'])
                else:
                    sizes.append(50.0)

            layers.append((
                positions,
                {
                    'name': 'AFM Niches',
                    'face_color': 'red',
                    'border_color': 'white',
                    'size': sizes,
                    'border_width': 0.1,
                    'features': {'niche_id': [n.id for n in self.niches]},
                },
                'points'
            ))

        return layers


class MechanomicsLoaderPlugin(OmicsLoaderPlugin):
    """
    Plugin for loading AFM Mechanomics data.

    Handles YAML files with 'Mechanomics' top-level key.
    """

    @property
    def omics_type(self) -> str:
        return "Mechanomics"

    @property
    def display_name(self) -> str:
        return "AFM Mechanomics"

    @property
    def supported_versions(self) -> List[str]:
        return ["0.1", "1.0"]

    def detect(self, config: Dict) -> bool:
        """Detect if config is mechanomics data"""
        return 'Mechanomics' in config

    def load(self, yaml_path: Path) -> MechanomicsLayer:
        """
        Load mechanomics data from YAML.

        Args:
            yaml_path: Path to YAML file

        Returns:
            Loaded MechanomicsLayer

        Raises:
            ValueError: If file format is invalid
        """
        yaml_path = Path(yaml_path)

        if not yaml_path.exists():
            raise FileNotFoundError(f"File not found: {yaml_path}")

        layer = MechanomicsLayer()

        try:
            layer.load_from_yaml(yaml_path)
        except Exception as e:
            raise ValueError(f"Failed to load mechanomics data: {e}")

        # Validate
        is_valid, errors = layer.validate()
        if not is_valid:
            print(f"⚠ Warning: Validation errors in {yaml_path.name}:")
            for error in errors:
                print(f"  - {error}")

        return layer

    def save(self, layer: MechanomicsLayer, yaml_path: Path) -> None:
        """
        Save mechanomics data to YAML.

        Args:
            layer: MechanomicsLayer to save
            yaml_path: Output path

        Raises:
            ValueError: If layer is invalid
        """
        # Validate before saving
        is_valid, errors = layer.validate()
        if not is_valid:
            raise ValueError(f"Cannot save invalid layer: {errors}")

        layer.save_to_yaml(yaml_path)
