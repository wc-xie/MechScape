# Module for parsing JPK optical calibration files (.jpk-opt-cal)
# These are text format files containing optical calibration data and coordinate transformations
# 
# Main functions:
# - parse_optical_calibration_file: Read and parse a .jpk-opt-cal file
# - get_calibration_value: Extract specific calibration values by key
# - get_coordinate_transform: Get coordinate transformation parameters
# - get_tip_scanner_transform: Get tip-scanner coordinate transformation (convenience function)

import os
from pathlib import Path
from typing import Dict, Any, Optional, List


def parse_optical_calibration_file(filepath: str) -> Dict[str, Any]:
    """
    Parse a JPK optical calibration file (.jpk-opt-cal) in text format.
    
    The file contains key=value pairs separated by newlines. Keys use dot notation
    to represent hierarchical structure (e.g., "optical-calibration.scanner-environment...").
    
    Parameters:
        filepath (str): Path to the .jpk-opt-cal file
    
    Returns:
        Dict[str, Any]: Dictionary containing all calibration data with hierarchical keys
    
    Raises:
        FileNotFoundError: If the file does not exist
        ValueError: If the file format is invalid
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> translatex = calib_data.get("optical-calibration.scanner-environment.coordinate-system-tree.coordinate-system-map.tip-scanner-base.parameters.transform.translatex")
        >>> print(f"Tip scanner base translatex: {translatex}")
    """
    
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Calibration file not found: {filepath}")
    
    calibration_data = {}
    
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                
                # Skip empty lines and comments
                if not line or line.startswith('#'):
                    continue
                
                # Parse key=value pairs
                if '=' not in line:
                    raise ValueError(f"Invalid format at line {line_num}: {line}")
                
                key, value = line.split('=', 1)
                key = key.strip()
                value = value.strip()
                
                # Handle escaped characters (e.g., \:)
                value = value.replace('\\:', ':')
                
                calibration_data[key] = value
    
    except IOError as e:
        raise IOError(f"Error reading calibration file: {e}")
    
    return calibration_data


def get_calibration_value(calibration_data: Dict[str, Any], 
                          key: str, 
                          default: Any = None,
                          as_float: bool = False) -> Any:
    """
    Extract a calibration value from parsed calibration data.
    
    Parameters:
        calibration_data (Dict): Dictionary from parse_optical_calibration_file()
        key (str): The full key path to retrieve
        default (Any): Default value if key not found
        as_float (bool): If True, convert value to float
    
    Returns:
        Any: The calibration value, or default if not found
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> x_center = get_calibration_value(calib_data, 
        ...     "optical-calibration.region.x", as_float=True)
    """
    
    value = calibration_data.get(key, default)
    
    if value is None:
        return default
    
    if as_float:
        try:
            return float(value)
        except (ValueError, TypeError):
            return default
    
    return value


def get_coordinate_transform(calibration_data: Dict[str, Any],
                             coordinate_system: str) -> Dict[str, float]:
    """
    Extract coordinate transformation parameters for a specific coordinate system.
    
    Parameters:
        calibration_data (Dict): Dictionary from parse_optical_calibration_file()
        coordinate_system (str): Name of the coordinate system (e.g., "tip-scanner-base", 
                                 "motor-stage-moved")
    
    Returns:
        Dict[str, float]: Dictionary containing transformation parameters:
            - scalex, scaley: Scale factors
            - shearx, sheary: Shear factors
            - translatex, translatey: Translation offsets
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> transform = get_coordinate_transform(calib_data, "tip-scanner-base")
        >>> print(f"Translation: ({transform['translatex']}, {transform['translatey']})")
    """
    
    base_prefix = f"optical-calibration.scanner-environment.coordinate-system-tree.coordinate-system-map.{coordinate_system}.parameters.transform"
    
    transform_params = {}
    param_names = ["scalex", "scaley", "shearx", "sheary", "translatex", "translatey"]
    
    for param in param_names:
        full_key = f"{base_prefix}.{param}"
        value = get_calibration_value(calibration_data, full_key, as_float=True)
        if value is not None:
            transform_params[param] = value
    
    return transform_params


def get_tip_scanner_transform(calibration_data: Dict[str, Any]) -> Dict[str, float]:
    """
    Convenience function to get tip-scanner-base coordinate transformation.
    
    This is a shortcut for the commonly used tip-scanner-base coordinate system.
    Returns the translation parameters (translatex, translatey) which are often
    the most important calibration values.
    
    Parameters:
        calibration_data (Dict): Dictionary from parse_optical_calibration_file()
    
    Returns:
        Dict[str, float]: Dictionary containing tip-scanner transformation parameters
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> transform = get_tip_scanner_transform(calib_data)
        >>> print(f"Tip scanner base translatex: {transform['translatex']}")
        >>> print(f"Tip scanner base translatey: {transform['translatey']}")
    """
    
    return get_coordinate_transform(calibration_data, "tip-scanner-base")


def get_scanner_environment_info(calibration_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract scanner environment information.
    
    Parameters:
        calibration_data (Dict): Dictionary from parse_optical_calibration_file()
    
    Returns:
        Dict[str, Any]: Dictionary containing scanner environment parameters:
            - active_xy_scanner_name: Name of the active XY scanner
            - scanner_list: List of available scanners
            - calibration_range_x_min/max: X calibration range
            - calibration_range_y_min/max: Y calibration range
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> env_info = get_scanner_environment_info(calib_data)
        >>> print(f"Active scanner: {env_info['active_xy_scanner_name']}")
    """
    
    scanner_info = {
        "active_xy_scanner_name": get_calibration_value(
            calibration_data, 
            "optical-calibration.scanner-environment.xy-scanners.active-xy-scanner.name"
        ),
        "scanner_list": get_calibration_value(
            calibration_data,
            "optical-calibration.scanner-environment.xy-scanners.list"
        ),
        "calibration_range_x_min": get_calibration_value(
            calibration_data,
            "optical-calibration.calibration-range.x.min",
            as_float=True
        ),
        "calibration_range_x_max": get_calibration_value(
            calibration_data,
            "optical-calibration.calibration-range.x.max",
            as_float=True
        ),
        "calibration_range_y_min": get_calibration_value(
            calibration_data,
            "optical-calibration.calibration-range.y.min",
            as_float=True
        ),
        "calibration_range_y_max": get_calibration_value(
            calibration_data,
            "optical-calibration.calibration-range.y.max",
            as_float=True
        ),
    }
    
    return scanner_info


def get_calibration_grid_info(calibration_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract calibration grid/region information.
    
    Parameters:
        calibration_data (Dict): Dictionary from parse_optical_calibration_file()
    
    Returns:
        Dict[str, Any]: Dictionary containing grid information:
            - region_x, region_y: Region center coordinates
            - region_width, region_height: Region dimensions
            - region_type: Type of region (e.g., "OPTIMIZED")
            - degree: Polynomial degree for calibration
            - num_positions: Number of calibration positions
            - image_width, image_height: Camera image dimensions
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> grid_info = get_calibration_grid_info(calib_data)
        >>> print(f"Grid points: {grid_info['num_positions']}")
        >>> print(f"Image size: {grid_info['image_width']}x{grid_info['image_height']}")
    """
    
    grid_info = {
        "region_x": get_calibration_value(
            calibration_data,
            "optical-calibration.region.x",
            as_float=True
        ),
        "region_y": get_calibration_value(
            calibration_data,
            "optical-calibration.region.y",
            as_float=True
        ),
        "region_width": get_calibration_value(
            calibration_data,
            "optical-calibration.region.width",
            as_float=True
        ),
        "region_height": get_calibration_value(
            calibration_data,
            "optical-calibration.region.height",
            as_float=True
        ),
        "region_type": get_calibration_value(
            calibration_data,
            "optical-calibration.region.type"
        ),
        "degree": get_calibration_value(
            calibration_data,
            "optical-calibration.degree",
            as_float=True
        ),
        "num_positions": get_calibration_value(
            calibration_data,
            "optical-calibration.num-positions",
            as_float=True
        ),
        "image_width": get_calibration_value(
            calibration_data,
            "optical-calibration.image-width",
            as_float=True
        ),
        "image_height": get_calibration_value(
            calibration_data,
            "optical-calibration.image-height",
            as_float=True
        ),
    }
    
    return grid_info


def get_all_coordinate_systems(calibration_data: Dict[str, Any]) -> List[str]:
    """
    List all available coordinate systems in the calibration data.
    
    Parameters:
        calibration_data (Dict): Dictionary from parse_optical_calibration_file()
    
    Returns:
        List[str]: List of coordinate system names
    
    Example:
        >>> calib_data = parse_optical_calibration_file("optical-calibration.jpk-opt-cal")
        >>> coord_systems = get_all_coordinate_systems(calib_data)
        >>> for system in coord_systems:
        ...     print(f"Found coordinate system: {system}")
    """
    
    prefix = "optical-calibration.scanner-environment.coordinate-system-tree.coordinate-system-map."
    coordinate_systems = set()
    
    for key in calibration_data.keys():
        if key.startswith(prefix):
            # Extract the coordinate system name
            remaining = key[len(prefix):]
            parts = remaining.split('.')
            if len(parts) > 0:
                coord_system = parts[0]
                coordinate_systems.add(coord_system)
    
    return sorted(list(coordinate_systems))


if __name__ == "__main__":
    # Example usage
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python parse_optical_calibration.py <path_to_jpk_opt_cal_file>")
        print("\nExample:")
        print("  python parse_optical_calibration.py optical-calibration.jpk-opt-cal")
        sys.exit(1)
    
    filepath = sys.argv[1]
    
    try:
        # Parse the file
        calib_data = parse_optical_calibration_file(filepath)
        print(f"Successfully loaded calibration file: {filepath}")
        print(f"Total parameters: {len(calib_data)}\n")
        
        # Get tip-scanner transform
        print("=== Tip-Scanner-Base Transform ===")
        tip_transform = get_tip_scanner_transform(calib_data)
        for key, value in tip_transform.items():
            print(f"  {key}: {value}")
        
        # Get scanner environment info
        print("\n=== Scanner Environment Info ===")
        env_info = get_scanner_environment_info(calib_data)
        for key, value in env_info.items():
            print(f"  {key}: {value}")
        
        # Get grid info
        print("\n=== Calibration Grid Info ===")
        grid_info = get_calibration_grid_info(calib_data)
        for key, value in grid_info.items():
            print(f"  {key}: {value}")
        
        # List all coordinate systems
        print("\n=== Available Coordinate Systems ===")
        coord_systems = get_all_coordinate_systems(calib_data)
        for system in coord_systems:
            transform = get_coordinate_transform(calib_data, system)
            if transform:
                print(f"  {system}:")
                for key, value in transform.items():
                    print(f"    {key}: {value}")
    
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error parsing file: {e}")
        sys.exit(1)
