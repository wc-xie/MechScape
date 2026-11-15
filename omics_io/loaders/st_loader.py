"""
Spatial Transcriptomics Loader Plugin

Loads and saves spatial transcriptomics data with proper coordinate management.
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
    ReferenceImage,
)
from ..coordinates import (
    CoordinateSpace,
    CoordinateFactory
)
from ..plugins import OmicsLoaderPlugin


class SpatialTranscriptomicsLayer(SpatialOmicsLayer):
    """
    Spatial Transcriptomics data layer.

    Native coordinate space is PIXEL (relative to capture slide image).
    """

    def __init__(self):
        """Initialize spatial transcriptomics layer"""
        super().__init__(
            metadata=OmicsMetadata(
                version="1.0",
                description="",
                sample_id="",
                created_at=datetime.now(),
                modified_at=datetime.now(),
                metadata={}
            ),
            coordinate_space=CoordinateSpace.PIXEL,
            unit="pixels"
        )
        self.sequencing_metadata: Dict[str, Any] = {}
        self.reference_image_meta: Dict[str, Any] = {}

    def load_from_yaml(self, yaml_path: Path) -> None:
        """
        Load spatial transcriptomics data from YAML.

        Args:
            yaml_path: Path to YAML configuration file
        """
        yaml_path = Path(yaml_path)
        base_path = yaml_path.parent

        with open(yaml_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        st_config = config.get('SpatialTranscriptomics', {})

        # Load metadata
        self.metadata.version = st_config.get('version', '1.0')
        self.metadata.description = st_config.get('description', '')
        self.metadata.sample_id = yaml_path.stem
        self.metadata.metadata = st_config.get('metadata', {})

        # Store sequencing metadata
        self.sequencing_metadata = self.metadata.metadata.get('sequencing_metrics', {})

        # Create coordinate system
        self.coordinate_system = CoordinateFactory.from_st_yaml(st_config)

        # Load channels
        for ch_config in st_config.get('channels', []):
            channel = Channel.from_dict(ch_config)
            self.add_channel(channel)

        # Load reference image (tissue PNG written by the generator)
        ref_meta = st_config.get('reference_image', {})
        self.reference_image_meta = ref_meta
        if ref_meta:
            rel_path = ref_meta.get('relative_image_path', '')
            if rel_path:
                img_path = base_path / rel_path
                ref_img = self._load_reference_image(img_path, ref_meta)
                if ref_img is not None:
                    self.add_reference_image(ref_img)

        # Load niches (barcoded spots)
        for niche_config in st_config.get('niches', []):
            niche = Niche.from_dict(niche_config)
            self.add_niche(niche)

        print(f"  Loaded {len(self.niches)} spots, {len(self.channels)} channels, "
              f"{len(self.reference_images)} reference image(s)")
        if self.sequencing_metadata:
            n_spots = self.sequencing_metadata.get('Number of Spots Under Tissue', 0)
            n_genes = self.sequencing_metadata.get('Total Genes Detected', 0)
            print(f"  Sequencing: {n_spots} spots, {n_genes} genes")

    def _load_reference_image(
        self, img_path: Path, ref_meta: Dict[str, Any]
    ) -> Optional[ReferenceImage]:
        """
        Load the tissue reference PNG for display in Napari.

        Args:
            img_path: Absolute path to the PNG file.
            ref_meta: reference_image section from the YAML.

        Returns:
            ReferenceImage or None if loading failed.
        """
        if not img_path.exists():
            print(f"  [INFO] Reference image not found: {img_path}")
            return None
        try:
            from PIL import Image  # type: ignore
            img = Image.open(str(img_path))
            img_data = np.array(img.convert("RGB"))
            calib = ref_meta.get("calibration", {})
            print(f"  Loaded reference image via PIL ({img_data.shape[1]}×{img_data.shape[0]})")
            return ReferenceImage(
                data=img_data,
                path=img_path,
                calibration=calib,
                metadata=ref_meta,
            )
        except Exception as e:
            print(f"  [WARNING] Could not load reference image {img_path.name}: {e}")
            return None

    def save_to_yaml(self, yaml_path: Path) -> None:
        """
        Save spatial transcriptomics data to YAML.

        Args:
            yaml_path: Output path for YAML file
        """
        yaml_path = Path(yaml_path)

        # Build configuration
        config = {
            'SpatialTranscriptomics': {
                'version': self.metadata.version,
                'description': self.metadata.description,
                'channels': [ch.to_dict() for ch in self.channels.values()],
                'niches': [niche.to_dict() for niche in self.niches],
                'metadata': self.metadata.metadata
            }
        }

        # Save to YAML
        with open(yaml_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)

        print(f"✓ Saved spatial transcriptomics data to {yaml_path}")

    def to_napari_layers(self) -> List[tuple]:
        """
        Convert to Napari layers with proper transforms.

        Returns one image layer (tissue PNG) and one points layer (spot
        positions), both in native pixel coordinates.

        Returns:
            List of (data, kwargs, layer_type) tuples
        """
        layers = []

        # ---- Reference image (tissue PNG) ----
        for i, ref_img in enumerate(self.reference_images):
            name = "ST Reference"
            if len(self.reference_images) > 1:
                name += f" {i + 1}"

            # Coordinates are in pixels, so scale = 1 px/px (identity).
            # If a pixel_to_um_ratio is available use it for physical display.
            calib = ref_img.calibration
            pixel_um = calib.get("pixel_to_um_ratio", None)
            if isinstance(pixel_um, (int, float)):
                scale = [pixel_um, pixel_um]
            else:
                scale = [1.0, 1.0]

            layers.append((
                ref_img.data,
                {
                    "name": name,
                    "scale": scale,
                    "translate": [0.0, 0.0],
                    "opacity": 0.9,
                    "colormap": "gray",
                    "blending": "translucent",
                },
                "image",
            ))

        # ---- Spot positions ----
        if self.niches:
            # Positions in native pixel space (PIXEL→WORLD is identity for ST)
            positions = self.get_positions(CoordinateSpace.WORLD)

            # Spot display size: use pixel scale if available, otherwise 100 px
            pixel_um = None
            if self.reference_images:
                calib = self.reference_images[0].calibration
                pixel_um = calib.get("pixel_to_um_ratio", None)

            if isinstance(pixel_um, (int, float)) and pixel_um > 0:
                # Visium spot diameter ≈ 55 μm → convert to pixels
                spot_size = 55.0 / pixel_um
            else:
                spot_size = 100.0  # default pixel diameter

            layers.append((
                positions,
                {
                    "name": "Transcriptomics Spots",
                    "face_color": "cyan",
                    "border_color": "yellow",
                    "size": spot_size,
                    "border_width": 0.2,
                    "opacity": 0.6,
                    "features": {"niche_id": [n.id for n in self.niches]},
                },
                "points",
            ))

        return layers

    def get_barcode_list(self) -> List[str]:
        """Get list of all barcodes"""
        barcodes = []
        for niche in self.niches:
            if 'barcode' in niche.metadata:
                barcodes.append(niche.metadata['barcode'])
        return barcodes

    def get_spot_by_barcode(self, barcode: str) -> Optional[Niche]:
        """Find spot by barcode"""
        for niche in self.niches:
            if niche.metadata.get('barcode') == barcode:
                return niche
        return None


class STLoaderPlugin(OmicsLoaderPlugin):
    """
    Plugin for loading Spatial Transcriptomics data.

    Handles YAML files with 'SpatialTranscriptomics' top-level key.
    """

    @property
    def omics_type(self) -> str:
        return "SpatialTranscriptomics"

    @property
    def display_name(self) -> str:
        return "Spatial Transcriptomics"

    @property
    def supported_versions(self) -> List[str]:
        return ["1.0"]

    def detect(self, config: Dict) -> bool:
        """Detect if config is spatial transcriptomics data"""
        return 'SpatialTranscriptomics' in config

    def load(self, yaml_path: Path) -> SpatialTranscriptomicsLayer:
        """
        Load spatial transcriptomics data from YAML.

        Args:
            yaml_path: Path to YAML file

        Returns:
            Loaded SpatialTranscriptomicsLayer

        Raises:
            ValueError: If file format is invalid
        """
        yaml_path = Path(yaml_path)

        if not yaml_path.exists():
            raise FileNotFoundError(f"File not found: {yaml_path}")

        layer = SpatialTranscriptomicsLayer()

        try:
            layer.load_from_yaml(yaml_path)
        except Exception as e:
            raise ValueError(f"Failed to load spatial transcriptomics data: {e}")

        # Validate
        is_valid, errors = layer.validate()
        if not is_valid:
            print(f"⚠ Warning: Validation errors in {yaml_path.name}:")
            for error in errors:
                print(f"  - {error}")

        return layer

    def save(self, layer: SpatialTranscriptomicsLayer, yaml_path: Path) -> None:
        """
        Save spatial transcriptomics data to YAML.

        Args:
            layer: SpatialTranscriptomicsLayer to save
            yaml_path: Output path

        Raises:
            ValueError: If layer is invalid
        """
        # Validate before saving
        is_valid, errors = layer.validate()
        if not is_valid:
            raise ValueError(f"Cannot save invalid layer: {errors}")

        layer.save_to_yaml(yaml_path)
