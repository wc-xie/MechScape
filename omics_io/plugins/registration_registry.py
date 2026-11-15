"""
Registration Method Plugin Registry

Provides extensible plugin system for registration methods.
New registration algorithms can be added by implementing RegistrationMethodPlugin.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any, TYPE_CHECKING

if TYPE_CHECKING:
    import napari


class RegistrationMethodPlugin(ABC):
    """
    Base class for registration method plugins.

    All registration methods (TPS, ICP, deep learning, etc.) implement this interface.
    """

    @property
    @abstractmethod
    def method_id(self) -> str:
        """
        Return unique method identifier.

        Examples: 'tps_landmark', 'icp_contour', 'deeplearning'
        """
        pass

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Return human-readable name for this method"""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Return description of the registration method"""
        pass

    @abstractmethod
    def setup(self, viewer: 'napari.Viewer', configs: List[Dict]) -> None:
        """
        Setup registration UI and controls in Napari viewer.

        Args:
            viewer: Napari viewer instance
            configs: List of omics configuration dictionaries
        """
        pass

    @abstractmethod
    def can_register(self, source_type: str, target_type: str) -> bool:
        """
        Check if method can register these omics types.

        Args:
            source_type: Source omics type (e.g., 'Mechanomics')
            target_type: Target omics type (e.g., 'SpatialTranscriptomics')

        Returns:
            True if this method can register these types
        """
        pass

    def get_parameters(self) -> Dict[str, Any]:
        """
        Get current registration parameters.

        Returns:
            Dictionary of parameter names to values
        """
        return {}

    def set_parameters(self, params: Dict[str, Any]) -> None:
        """
        Set registration parameters.

        Args:
            params: Dictionary of parameter names to values
        """
        pass


class RegistrationRegistry:
    """
    Registry for registration method plugins.

    Singleton pattern - use get_registration_registry() to access the instance.
    """

    _instance: Optional['RegistrationRegistry'] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._methods: Dict[str, RegistrationMethodPlugin] = {}
            cls._instance._initialized = False
        return cls._instance

    def register(self, method: RegistrationMethodPlugin) -> None:
        """
        Register a registration method plugin.

        Args:
            method: Registration method plugin instance

        Raises:
            ValueError: If method with this ID is already registered
        """
        method_id = method.method_id

        if method_id in self._methods:
            print(f"⚠ Warning: Overwriting registration method {method_id}")

        self._methods[method_id] = method
        print(f"✓ Registered registration method: {method.display_name} ({method_id})")

    def unregister(self, method_id: str) -> None:
        """
        Unregister a registration method.

        Args:
            method_id: Method identifier to unregister
        """
        if method_id in self._methods:
            del self._methods[method_id]
            print(f"✓ Unregistered registration method: {method_id}")

    def get_method(self, method_id: str) -> RegistrationMethodPlugin:
        """
        Get specific registration method.

        Args:
            method_id: Method identifier

        Returns:
            Registration method plugin instance

        Raises:
            ValueError: If no method registered with this ID
        """
        if method_id not in self._methods:
            available = ', '.join(self._methods.keys())
            raise ValueError(
                f"No method registered with ID '{method_id}'. "
                f"Available methods: {available}"
            )

        return self._methods[method_id]

    def has_method(self, method_id: str) -> bool:
        """Check if method exists"""
        return method_id in self._methods

    def get_compatible_methods(self,
                               source_type: str,
                               target_type: str) -> List[RegistrationMethodPlugin]:
        """
        Get methods compatible with these omics types.

        Args:
            source_type: Source omics type
            target_type: Target omics type

        Returns:
            List of compatible registration methods
        """
        compatible = []
        for method in self._methods.values():
            if method.can_register(source_type, target_type):
                compatible.append(method)
        return compatible

    def setup_all(self, viewer: 'napari.Viewer', configs: List[Dict]) -> None:
        """
        Setup all registered methods in viewer.

        Args:
            viewer: Napari viewer instance
            configs: List of omics configurations
        """
        for method in self._methods.values():
            try:
                method.setup(viewer, configs)
                print(f"✓ Setup {method.display_name}")
            except Exception as e:
                print(f"✗ Failed to setup {method.display_name}: {e}")

    def list_methods(self) -> List[str]:
        """
        List all registered method IDs.

        Returns:
            List of method identifiers
        """
        return list(self._methods.keys())

    def get_method_info(self) -> Dict[str, Dict[str, str]]:
        """
        Get information about all registered methods.

        Returns:
            Dictionary mapping method ID to method info
        """
        info = {}
        for method_id, method in self._methods.items():
            info[method_id] = {
                'display_name': method.display_name,
                'description': method.description,
                'method_id': method.method_id
            }
        return info

    def __repr__(self) -> str:
        """String representation"""
        methods_str = '\n  '.join(
            f"{method_id}: {method.display_name}"
            for method_id, method in sorted(self._methods.items())
        )
        return f"RegistrationRegistry(\n  {methods_str}\n)"


# Global registry instance
_global_reg_registry: Optional[RegistrationRegistry] = None


def get_registration_registry() -> RegistrationRegistry:
    """
    Get the global registration registry instance.

    Returns:
        RegistrationRegistry singleton
    """
    global _global_reg_registry
    if _global_reg_registry is None:
        _global_reg_registry = RegistrationRegistry()
    return _global_reg_registry
