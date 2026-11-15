"""
Omics Loader Plugin Registry

Provides extensible plugin system for loading different omics types.
New omics types can be added by implementing OmicsLoaderPlugin and registering.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Type, Optional
from pathlib import Path
import yaml

from ..base import SpatialOmicsLayer


class OmicsLoaderPlugin(ABC):
    """
    Base class for omics loader plugins.

    All omics type loaders (AFM, ST, IF, proteomics, etc.) implement this interface.
    """

    @property
    @abstractmethod
    def omics_type(self) -> str:
        """
        Return omics type identifier.

        Examples: 'Mechanomics', 'SpatialTranscriptomics', 'Proteomics'
        """
        pass

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Return human-readable name for this omics type"""
        pass

    @property
    @abstractmethod
    def supported_versions(self) -> List[str]:
        """Return list of supported YAML versions"""
        pass

    @abstractmethod
    def detect(self, config: Dict) -> bool:
        """
        Detect if config matches this omics type.

        Args:
            config: Loaded YAML configuration dictionary

        Returns:
            True if this loader can handle the config
        """
        pass

    @abstractmethod
    def load(self, yaml_path: Path) -> SpatialOmicsLayer:
        """
        Load omics data from YAML file.

        Args:
            yaml_path: Path to YAML configuration file

        Returns:
            Loaded SpatialOmicsLayer instance

        Raises:
            ValueError: If file format is invalid
            FileNotFoundError: If required files are missing
        """
        pass

    @abstractmethod
    def save(self, layer: SpatialOmicsLayer, yaml_path: Path) -> None:
        """
        Save omics data to YAML file.

        Args:
            layer: SpatialOmicsLayer to save
            yaml_path: Output path for YAML file

        Raises:
            ValueError: If layer data is invalid
        """
        pass

    def validate_config(self, config: Dict) -> tuple[bool, List[str]]:
        """
        Validate configuration structure.

        Args:
            config: Configuration dictionary

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []

        # Check version
        omics_config = config.get(self.omics_type, {})
        version = omics_config.get('version', '')

        if version not in self.supported_versions:
            errors.append(
                f"Unsupported version {version}. "
                f"Supported: {', '.join(self.supported_versions)}"
            )

        return len(errors) == 0, errors


class OmicsRegistry:
    """
    Registry for omics loader plugins.

    Singleton pattern - use get_omics_registry() to access the instance.
    """

    _instance: Optional['OmicsRegistry'] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._loaders: Dict[str, OmicsLoaderPlugin] = {}
            cls._instance._initialized = False
        return cls._instance

    def register(self, loader: OmicsLoaderPlugin) -> None:
        """
        Register an omics loader plugin.

        Args:
            loader: Loader plugin instance

        Raises:
            ValueError: If loader with this type is already registered
        """
        omics_type = loader.omics_type

        if omics_type in self._loaders:
            print(f"⚠ Warning: Overwriting loader for {omics_type}")

        self._loaders[omics_type] = loader
        print(f"✓ Registered omics loader: {loader.display_name} ({omics_type})")

    def unregister(self, omics_type: str) -> None:
        """
        Unregister an omics loader.

        Args:
            omics_type: Type identifier to unregister
        """
        if omics_type in self._loaders:
            del self._loaders[omics_type]
            print(f"✓ Unregistered omics loader: {omics_type}")

    def get_loader(self, omics_type: str) -> OmicsLoaderPlugin:
        """
        Get loader for specific omics type.

        Args:
            omics_type: Omics type identifier

        Returns:
            Loader plugin instance

        Raises:
            ValueError: If no loader registered for this type
        """
        if omics_type not in self._loaders:
            available = ', '.join(self._loaders.keys())
            raise ValueError(
                f"No loader registered for '{omics_type}'. "
                f"Available loaders: {available}"
            )

        return self._loaders[omics_type]

    def has_loader(self, omics_type: str) -> bool:
        """Check if loader exists for omics type"""
        return omics_type in self._loaders

    def detect_omics_type(self, yaml_path: Path) -> Optional[str]:
        """
        Auto-detect omics type from YAML file.

        Args:
            yaml_path: Path to YAML file

        Returns:
            Omics type string, or None if no loader matches
        """
        try:
            with open(yaml_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)

            for loader in self._loaders.values():
                if loader.detect(config):
                    return loader.omics_type

        except Exception as e:
            print(f"✗ Error detecting omics type from {yaml_path}: {e}")

        return None

    def load(self, yaml_path: Path) -> SpatialOmicsLayer:
        """
        Auto-detect omics type and load data.

        Args:
            yaml_path: Path to YAML file

        Returns:
            Loaded SpatialOmicsLayer

        Raises:
            ValueError: If no loader can handle the file
        """
        yaml_path = Path(yaml_path)

        # Try to detect omics type
        omics_type = self.detect_omics_type(yaml_path)

        if omics_type is None:
            raise ValueError(
                f"Could not detect omics type for {yaml_path}. "
                f"File may be corrupted or unsupported."
            )

        # Load using detected loader
        loader = self.get_loader(omics_type)
        print(f"Loading {yaml_path.name} as {omics_type}...")

        return loader.load(yaml_path)

    def list_loaders(self) -> List[str]:
        """
        List all registered omics types.

        Returns:
            List of omics type identifiers
        """
        return list(self._loaders.keys())

    def get_loader_info(self) -> Dict[str, Dict[str, any]]:
        """
        Get information about all registered loaders.

        Returns:
            Dictionary mapping omics type to loader info
        """
        info = {}
        for omics_type, loader in self._loaders.items():
            info[omics_type] = {
                'display_name': loader.display_name,
                'supported_versions': loader.supported_versions,
                'omics_type': loader.omics_type
            }
        return info

    def __repr__(self) -> str:
        """String representation"""
        loaders_str = '\n  '.join(
            f"{typ}: {loader.display_name}"
            for typ, loader in sorted(self._loaders.items())
        )
        return f"OmicsRegistry(\n  {loaders_str}\n)"


# Global registry instance
_global_registry: Optional[OmicsRegistry] = None


def get_omics_registry() -> OmicsRegistry:
    """
    Get the global omics registry instance.

    Returns:
        OmicsRegistry singleton
    """
    global _global_registry
    if _global_registry is None:
        _global_registry = OmicsRegistry()
    return _global_registry
