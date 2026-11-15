"""
Base Omics Layer Data Structures

Defines the unified data model for all omics types.
All spatial omics (AFM, ST, proteomics, etc.) inherit from these base classes.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional
import numpy as np


@dataclass
class OmicsMetadata:
    """
    Metadata common to all omics types.

    Stores version, description, sample information, and timestamps.
    """
    version: str
    description: str
    sample_id: str
    created_at: datetime
    modified_at: datetime
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for YAML serialization"""
        return {
            'version': self.version,
            'description': self.description,
            'sample_id': self.sample_id,
            'created_at': self.created_at.isoformat(),
            'modified_at': self.modified_at.isoformat(),
            'metadata': self.metadata
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'OmicsMetadata':
        """Create from dictionary loaded from YAML"""
        return cls(
            version=data.get('version', '0.1'),
            description=data.get('description', ''),
            sample_id=data.get('sample_id', ''),
            created_at=datetime.fromisoformat(data['created_at'])
                      if 'created_at' in data else datetime.now(),
            modified_at=datetime.fromisoformat(data['modified_at'])
                       if 'modified_at' in data else datetime.now(),
            metadata=data.get('metadata', {})
        )


@dataclass
class Channel:
    """
    Individual measurement channel.

    Represents a single type of measurement (e.g., Young's modulus,
    gene expression, fluorescence intensity).
    """
    name: str
    type: str  # e.g., 'young_modulus', 'gene_expression', 'fluorescence'
    unit: str  # e.g., 'Pa', 'counts', 'AU'
    source: str  # e.g., 'fitted', 'integrated', 'sequencing', 'imaging'
    data: Optional[np.ndarray] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for YAML serialization"""
        result = {
            'name': self.name,
            'type': self.type,
            'unit': self.unit,
            'source': self.source,
        }
        # Add any additional metadata fields
        result.update(self.metadata)
        return result

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Channel':
        """Create from dictionary loaded from YAML with robust handling."""
        # Extract standard fields
        standard_fields = {'name', 'type', 'unit', 'source'}
        metadata = {k: v for k, v in data.items() if k not in standard_fields}

        return cls(
            name=str(data.get('name', 'unknown')),
            type=str(data.get('type', 'unknown')),
            unit=str(data.get('unit', 'unknown')),
            source=str(data.get('source', 'unknown')),
            metadata=metadata
        )


@dataclass
class Niche:
    """
    Single spatial measurement location.

    Represents one measurement site (AFM niche, ST spot, etc.).
    Includes position, area, channel-specific data, and metadata.
    """
    id: str
    position: np.ndarray  # 2D or 3D coordinates [y, x] or [z, y, x]
    area: Optional[Dict[str, float]] = None  # e.g., {'width': 100, 'height': 100}
    pixel: Optional[Dict[str, int]] = None  # e.g., {'width': 256, 'height': 256}
    channels: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for YAML serialization"""
        result = {
            'id': self.id,
            'position': {
                'x': float(self.position[1]) if len(self.position) >= 2 else 0.0,
                'y': float(self.position[0]) if len(self.position) >= 1 else 0.0,
            }
        }

        if len(self.position) > 2:
            result['position']['z'] = float(self.position[2])

        if self.area is not None:
            result['area'] = self.area

        if self.pixel is not None:
            result['pixel'] = self.pixel

        if self.channels:
            result['channels'] = self.channels

        result.update(self.metadata)

        return result

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Niche':
        """Create from dictionary loaded from YAML with robust handling of unknown values."""
        # Helper function to safely convert to float
        def safe_float(value, default=0.0):
            if value is None or value == 'unknown':
                return default
            try:
                return float(value)
            except (TypeError, ValueError):
                return default

        # Extract position with robust handling
        pos_dict = data.get('position', {'x': 0.0, 'y': 0.0})
        x = safe_float(pos_dict.get('x', 0.0))
        y = safe_float(pos_dict.get('y', 0.0))
        position = np.array([y, x])

        if 'z' in pos_dict:
            z = safe_float(pos_dict.get('z', 0.0))
            position = np.array([z, y, x])

        # Handle area with robust conversion
        area = data.get('area')
        if area:
            area = {
                k: safe_float(v) if v != 'unknown' else v
                for k, v in area.items()
            }

        # Handle pixel with robust conversion
        pixel = data.get('pixel')
        if pixel:
            pixel = {
                k: int(safe_float(v)) if v != 'unknown' else v
                for k, v in pixel.items()
            }

        # Extract standard fields
        standard_fields = {'id', 'position', 'area', 'pixel', 'channels'}
        metadata = {k: v for k, v in data.items() if k not in standard_fields}

        # Ensure id is string
        niche_id = str(data.get('id', ''))

        return cls(
            id=niche_id,
            position=position,
            area=area,
            pixel=pixel,
            channels=data.get('channels', {}),
            metadata=metadata
        )


@dataclass
class ReferenceImage:
    """
    Reference image for spatial context.

    Stores image data along with calibration and metadata.
    """
    data: np.ndarray  # Image pixel data
    path: Path  # Path to original image file
    calibration: Dict[str, Any]  # Calibration parameters
    metadata: Dict[str, Any] = field(default_factory=dict)

    def get_pixel_size(self) -> float:
        """Get pixel size in physical units"""
        if 'pixel_to_um_ratio' in self.calibration:
            return self.calibration['pixel_to_um_ratio']
        return 1.0

    def get_origin(self) -> Tuple[float, float]:
        """Get origin coordinates"""
        if 'coordinate_origin_um' in self.metadata:
            origin = self.metadata['coordinate_origin_um']
            return origin.get('x', 0.0), origin.get('y', 0.0)
        return 0.0, 0.0


class OmicsLayer(ABC):
    """
    Abstract base class for all omics data types.

    Provides common interface for loading, saving, and validating omics data.
    All specific omics types (Mechanomics, SpatialTranscriptomics, etc.)
    inherit from this class.
    """

    def __init__(self, metadata: OmicsMetadata):
        """
        Initialize omics layer.

        Args:
            metadata: Omics metadata
        """
        self.metadata = metadata
        self.channels: Dict[str, Channel] = {}
        self.niches: List[Niche] = []

    @abstractmethod
    def load_from_yaml(self, yaml_path: Path) -> None:
        """
        Load omics data from YAML configuration.

        Args:
            yaml_path: Path to YAML file
        """
        pass

    @abstractmethod
    def save_to_yaml(self, yaml_path: Path) -> None:
        """
        Save omics data to YAML configuration.

        Args:
            yaml_path: Path to output YAML file
        """
        pass

    @abstractmethod
    def validate(self) -> Tuple[bool, List[str]]:
        """
        Validate data integrity.

        Returns:
            Tuple of (is_valid, list_of_error_messages)
        """
        pass

    def add_channel(self, channel: Channel) -> None:
        """Add a channel to this omics layer"""
        self.channels[channel.name] = channel

    def add_niche(self, niche: Niche) -> None:
        """Add a niche to this omics layer"""
        self.niches.append(niche)

    def get_channel(self, name: str) -> Optional[Channel]:
        """Get channel by name"""
        return self.channels.get(name)

    def get_niche(self, niche_id: str) -> Optional[Niche]:
        """Get niche by ID"""
        for niche in self.niches:
            if niche.id == niche_id:
                return niche
        return None

    def get_niche_positions(self) -> np.ndarray:
        """
        Get all niche positions as array.

        Returns:
            Nx2 or Nx3 array of positions
        """
        if not self.niches:
            return np.array([])

        return np.array([niche.position for niche in self.niches])

    def get_channel_names(self) -> List[str]:
        """Get list of all channel names"""
        return list(self.channels.keys())

    def get_niche_count(self) -> int:
        """Get number of niches"""
        return len(self.niches)

    def __repr__(self) -> str:
        """String representation"""
        return (
            f"{self.__class__.__name__}(\n"
            f"  sample_id='{self.metadata.sample_id}',\n"
            f"  version='{self.metadata.version}',\n"
            f"  channels={len(self.channels)},\n"
            f"  niches={len(self.niches)}\n"
            f")"
        )
