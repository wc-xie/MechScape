"""
Dynamic YAML-like metadata extractor for JPK files.
Creates nested structure based on actual file content with helper functions for common parameters.
"""

import os
import re
from typing import Dict, Any, Union

class DynamicMetadataExtractor:
    """Dynamic metadata extractor that builds YAML-like structure from file content."""
    
    def __init__(self):
        self.metadata = {}
    
    def parse_properties(self, properties_dict: dict) -> dict:
        """
        Convert flat dot-separated properties into nested YAML-like structure.
        
        Args:
            properties_dict: Dictionary of key=value pairs from properties file
            
        Returns:
            Nested dictionary with hierarchical structure
        """
        result = {}
        
        for key, value in properties_dict.items():
            if key.startswith('#') or not key.strip():
                continue
                
            # Convert value types
            converted_value = self._convert_value(value)
            
            # Split key into path components
            path_parts = key.split('.')
            
            # Navigate/create nested structure
            current_dict = result
            for i, part in enumerate(path_parts[:-1]):
                if part not in current_dict:
                    current_dict[part] = {}
                elif not isinstance(current_dict[part], dict):
                    # If there's already a non-dict value, convert to dict with special key
                    old_value = current_dict[part]
                    current_dict[part] = {'_value': old_value}
                current_dict = current_dict[part]
            
            # Set final value
            final_key = path_parts[-1]
            if final_key in current_dict and isinstance(current_dict[final_key], dict):
                # If final key already exists as dict, add value with special key
                current_dict[final_key]['_value'] = converted_value
            else:
                current_dict[final_key] = converted_value
        
        return result
    
    def _convert_value(self, value: str) -> Union[str, int, float, bool]:
        """Convert string value to appropriate type."""
        if not isinstance(value, str):
            return value
            
        value = value.strip()
        
        # Boolean
        if value.lower() in ('true', 'false'):
            return value.lower() == 'true'
        
        # Empty or NaN
        if not value or value.lower() == 'nan':
            return None
        
        # Scientific notation or float
        try:
            if 'E' in value.upper() or '.' in value:
                return float(value)
        except ValueError:
            pass
        
        # Integer
        try:
            return int(value)
        except ValueError:
            pass
        
        # String (default)
        return value
    
    def extract_metadata(self, properties_dict: dict, filepath: str = None) -> dict:
        """
        Extract complete metadata with file info and dynamic structure.
        
        Args:
            properties_dict: Raw properties dictionary
            filepath: Optional file path for file info
            
        Returns:
            Complete metadata with file info and nested structure
        """
        # Build dynamic structure
        dynamic_structure = self.parse_properties(properties_dict)
        
        # Create complete metadata
        metadata = {
            'file': self._extract_file_info(filepath, dynamic_structure),
            'content': dynamic_structure  # All original content in nested form
        }
        
        return metadata
    
    def _extract_file_info(self, filepath: str, content: dict) -> dict:
        """Extract basic file information."""
        file_info = {}
        
        if filepath:
            file_info.update({
                'path': filepath,
                'name': os.path.basename(filepath),
                'size_bytes': os.path.getsize(filepath) if os.path.exists(filepath) else 0
            })
        
        # Try to get file type from content
        if 'type' in content:
            file_info['type'] = content['type']
        elif 'jpk-data-file' in content:
            file_info['jpk_data_file'] = content['jpk-data-file']
        
        return file_info

class CommonParameterAccessor:
    """Helper functions to access common parameters from dynamic metadata structure."""
    
    def __init__(self, metadata: dict):
        self.metadata = metadata
        self.content = metadata.get('content', {})
    
    def get_instrument_name(self) -> str:
        """Get instrument name."""
        # Try different possible paths
        paths = [
            'quantitative-imaging-map.description.instrument',
            'force-scan-map.description.instrument',
            'force-scan-series.description.instrument'
        ]
        
        for path in paths:
            value = self._get_nested_value(path)
            if value:
                return value
        
        return "Unknown"
    
    def get_software_version(self) -> str:
        """Get JPK software version."""
        paths = [
            'quantitative-imaging-map.description.source-software',
            'force-scan-map.description.source-software', 
            'force-scan-series.description.source-software'
        ]
        
        for path in paths:
            value = self._get_nested_value(path)
            if value:
                return value
        
        return "Unknown"
    
    def get_scan_size(self) -> dict:
        """Get scan size in meters."""
        prefix = self._get_map_prefix()
        if not prefix:
            return {'x': None, 'y': None}
        
        x_size = self._get_nested_value(f'{prefix}.position-pattern.grid.ulength')
        y_size = self._get_nested_value(f'{prefix}.position-pattern.grid.vlength')
        
        return {
            'x': x_size,
            'y': y_size,
            'x_nm': x_size * 1e9 if x_size else None,
            'y_nm': y_size * 1e9 if y_size else None
        }
    
    def get_grid_pixels(self) -> dict:
        """Get grid pixel dimensions."""
        prefix = self._get_map_prefix()
        if not prefix:
            return {'x': None, 'y': None}
        
        x_pixels = self._get_nested_value(f'{prefix}.position-pattern.grid.ilength')
        y_pixels = self._get_nested_value(f'{prefix}.position-pattern.grid.jlength')
        
        return {
            'x': x_pixels,
            'y': y_pixels,
            'total': x_pixels * y_pixels if x_pixels and y_pixels else None
        }
    
    def get_pixel_size(self) -> dict:
        """Get pixel size in nm."""
        scan_size = self.get_scan_size()
        grid_pixels = self.get_grid_pixels()
        
        if not all([scan_size['x'], scan_size['y'], grid_pixels['x'], grid_pixels['y']]):
            return {'x': None, 'y': None}
        
        pixel_x = scan_size['x_nm'] / grid_pixels['x']
        pixel_y = scan_size['y_nm'] / grid_pixels['y']
        
        return {
            'x': pixel_x,
            'y': pixel_y
        }
    
    def get_feedback_mode(self) -> str:
        """Get feedback mode."""
        prefix = self._get_map_prefix()
        if not prefix:
            return "Unknown"
        
        return self._get_nested_value(f'{prefix}.feedback-mode.name') or "Unknown"
    
    def get_scan_times(self) -> dict:
        """Get scan start and end times."""
        prefix = self._get_map_prefix()
        if not prefix:
            return {'start': None, 'end': None}
        
        start_time = self._get_nested_value(f'{prefix}.start-time')
        end_time = self._get_nested_value(f'{prefix}.end-time')
        
        return {
            'start': start_time,
            'end': end_time
        }
    
    def get_force_settings(self) -> dict:
        """Get force measurement settings."""
        prefix = self._get_map_prefix()
        if not prefix:
            return {}
        
        settings_base = f'{prefix}.settings.force-settings'
        
        return {
            'setpoint': self._get_nested_value(f'{settings_base}.relative-setpoint'),
            'extend': {
                'duration': self._get_nested_value(f'{settings_base}.extend.duration'),
                'num_points': self._get_nested_value(f'{settings_base}.extend.num-points'),
                'z_start': self._get_nested_value(f'{settings_base}.extend.z-start'),
                'z_end': self._get_nested_value(f'{settings_base}.extend.z-end'),
                'setpoint': self._get_nested_value(f'{settings_base}.extend.setpoint')
            },
            'retract': {
                'duration': self._get_nested_value(f'{settings_base}.retract.duration'),
                'num_points': self._get_nested_value(f'{settings_base}.retract.num-points'),
                'z_start': self._get_nested_value(f'{settings_base}.retract.z-start'),
                'z_end': self._get_nested_value(f'{settings_base}.retract.z-end'),
                'setpoint': self._get_nested_value(f'{settings_base}.retract.setpoint')
            }
        }
    
    def get_curve_range(self) -> dict:
        """Get curve index range."""
        prefix = self._get_map_prefix()
        if not prefix:
            return {'min': None, 'max': None, 'total': None}
        
        min_idx = self._get_nested_value(f'{prefix}.indexes.min')
        max_idx = self._get_nested_value(f'{prefix}.indexes.max')
        
        total = (max_idx - min_idx + 1) if min_idx is not None and max_idx is not None else None
        
        return {
            'min': min_idx,
            'max': max_idx,
            'total': total
        }
    
    @staticmethod
    def _matmul(left, right):
        """Multiply two 2x2 matrices represented as nested tuples."""
        return (
            (
                left[0][0] * right[0][0] + left[0][1] * right[1][0],
                left[0][0] * right[0][1] + left[0][1] * right[1][1],
            ),
            (
                left[1][0] * right[0][0] + left[1][1] * right[1][0],
                left[1][0] * right[0][1] + left[1][1] * right[1][1],
            ),
        )

    @staticmethod
    def _matvec(matrix, vector):
        """Apply a 2x2 matrix to an xy vector."""
        return (
            matrix[0][0] * vector[0] + matrix[0][1] * vector[1],
            matrix[1][0] * vector[0] + matrix[1][1] * vector[1],
        )

    @staticmethod
    def _node_affine(node):
        """Return the child-to-parent affine transform stored on a tree node."""
        transform = node.get('parameters', {}).get('transform', {})
        matrix = (
            (float(transform.get('scalex', 1.0)), float(transform.get('shearx', 0.0))),
            (float(transform.get('sheary', 0.0)), float(transform.get('scaley', 1.0))),
        )
        translation = (
            float(transform.get('translatex', 0.0)),
            float(transform.get('translatey', 0.0)),
        )
        return matrix, translation

    def _affine_to_world(self, tree: dict, start: str):
        """Compose the coordinate-system tree from ``start`` up to ``world``."""
        matrix = ((1.0, 0.0), (0.0, 1.0))
        translation = (0.0, 0.0)
        current = start
        visited = set()

        while current != 'world':
            if current in visited or current not in tree:
                return None
            visited.add(current)

            node = tree[current]
            node_matrix, node_translation = self._node_affine(node)
            transformed_translation = self._matvec(node_matrix, translation)
            translation = (
                transformed_translation[0] + node_translation[0],
                transformed_translation[1] + node_translation[1],
            )
            matrix = self._matmul(node_matrix, matrix)

            reference = node.get('reference-identifier', {})
            current = reference.get('name') if isinstance(reference, dict) else None
            if not current:
                return None

        return matrix, translation

    @classmethod
    def _apply_inverse_affine(cls, affine, point):
        """Map a world point into a local coordinate system."""
        matrix, translation = affine
        dx = point[0] - translation[0]
        dy = point[1] - translation[1]
        det = matrix[0][0] * matrix[1][1] - matrix[0][1] * matrix[1][0]
        if abs(det) < 1e-15:
            return None
        return (
            (matrix[1][1] * dx - matrix[0][1] * dy) / det,
            (-matrix[1][0] * dx + matrix[0][0] * dy) / det,
        )

    def get_surface_position(self) -> dict:
        """Get the force-map centre in the sample-surface coordinate frame.

        JPK stores the motor-stage and scanner/tip branches in a common world
        tree.  The map centre is the grid centre expressed in
        ``tip-scanner-base`` coordinates.  It must first be mapped to world and
        then into ``surface`` coordinates; adding the motor-stage translation
        gives the opposite sign and omits the grid-centre displacement.
        """
        prefix = self._get_map_prefix()
        empty = {
            'x': None,
            'y': None,
            'x_mm': None,
            'y_mm': None,
            'coordinate_frame': 'sample-surface',
        }
        if not prefix:
            return empty

        tree_path = (
            f'{prefix}.environment.xy-scanner-position-map.'
            'coordinate-system-tree.coordinate-system-map'
        )
        tree = self._get_nested_value(tree_path)
        if not isinstance(tree, dict):
            return empty

        tip_to_world = self._affine_to_world(tree, 'tip-scanner-base')
        surface_to_world = self._affine_to_world(tree, 'surface')
        if tip_to_world is None or surface_to_world is None:
            return empty

        grid_x = self._get_nested_value(f'{prefix}.position-pattern.grid.xcenter')
        grid_y = self._get_nested_value(f'{prefix}.position-pattern.grid.ycenter')
        grid = (
            float(grid_x) if grid_x is not None else 0.0,
            float(grid_y) if grid_y is not None else 0.0,
        )

        tip_matrix, tip_translation = tip_to_world
        transformed_grid = self._matvec(tip_matrix, grid)
        tip_world = (
            transformed_grid[0] + tip_translation[0],
            transformed_grid[1] + tip_translation[1],
        )
        surface = self._apply_inverse_affine(surface_to_world, tip_world)
        if surface is None:
            return empty

        return {
            'x': surface[0],
            'y': surface[1],
            'x_mm': surface[0] * 1000,
            'y_mm': surface[1] * 1000,
            'coordinate_frame': 'sample-surface',
            'grid_center_m': {'x': grid[0], 'y': grid[1]},
            'tip_world_m': {'x': tip_world[0], 'y': tip_world[1]},
            'surface_world_origin_m': {
                'x': surface_to_world[1][0],
                'y': surface_to_world[1][1],
            },
        }

    def get_stage_position(self) -> dict:
        """Backward-compatible alias for :meth:`get_surface_position`.

        The historical key is retained because existing layer generators read
        ``stage_position``.  Its values are sample-surface coordinates, not the
        raw motor-stage translation.
        """
        return self.get_surface_position()
    
    def _get_map_prefix(self) -> str:
        """Determine the map prefix (quantitative-imaging-map, force-scan-map, etc.)."""
        possible_prefixes = [
            'quantitative-imaging-map',
            'force-scan-map', 
            'force-scan-series'
        ]
        
        for prefix in possible_prefixes:
            if prefix in self.content:
                return prefix
        
        return None
    
    def _get_nested_value(self, dot_path: str):
        """Get value from nested dictionary using dot-separated path."""
        keys = dot_path.split('.')
        current = self.content
        
        for key in keys:
            if isinstance(current, dict) and key in current:
                current = current[key]
            else:
                return None
        
        return current
    
    def to_simple_dict(self) -> dict:
        """Convert to simple flat dictionary for compatibility."""
        surface_position = self.get_surface_position()
        return {
            'file': self.metadata.get('file', {}),
            'instrument_name': self.get_instrument_name(),
            'software_version': self.get_software_version(),
            'feedback_mode': self.get_feedback_mode(),
            'scan_size': self.get_scan_size(),
            'grid_pixels': self.get_grid_pixels(),
            'pixel_size': self.get_pixel_size(),
            'scan_times': self.get_scan_times(),
            'force_settings': self.get_force_settings(),
            'curve_range': self.get_curve_range(),
            'surface_position': surface_position,
            'stage_position': surface_position
        }


def create_dynamic_metadata(properties_dict: dict, filepath: str = None) -> tuple:
    """
    Create dynamic metadata structure and accessor.
    
    Args:
        properties_dict: Raw properties from header file
        filepath: Optional file path
        
    Returns:
        Tuple of (metadata_dict, accessor_object)
    """
    extractor = DynamicMetadataExtractor()
    metadata = extractor.extract_metadata(properties_dict, filepath)
    accessor = CommonParameterAccessor(metadata)
    
    return metadata, accessor
