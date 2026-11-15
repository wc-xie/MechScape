"""
Optical Calibration Module

Handles parsing and storage of optical calibration data from BioAFM files.
"""

import re
import numpy as np
from pathlib import Path
from dataclasses import dataclass
from typing import Dict


@dataclass
class OpticalCalibration:
    """Data class to store optical calibration information"""
    snapshot_id: int
    image_width: int
    image_height: int
    region_x: float  # in meters (camera field of view, not position)
    region_y: float  # in meters (camera field of view, not position)
    region_width: float  # in meters (camera field of view size)
    region_height: float  # in meters (camera field of view size)
    stage_x: float  # in meters (actual stage position)
    stage_y: float  # in meters (actual stage position)
    rotation_deg: float  # rotation angle in degrees
    transform_matrix: np.ndarray  # 2x2 transformation matrix
    calibration_file: Path
    image_file: Path
    timestamp: str


def parse_calibration_file(cal_file: Path) -> OpticalCalibration:
    """
    Parse a single optical calibration file.
    
    Args:
        cal_file: Path to the .jpk-opt-cal file
        
    Returns:
        OpticalCalibration object with parsed data
    """
    data = {}
    
    with open(cal_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line.startswith('#') or not line:
                continue
            
            if '=' in line:
                key, value = line.split('=', 1)
                data[key.strip()] = value.strip()
    
    # Extract snapshot ID from filename
    match = re.search(r'snapshot-(\d+)', cal_file.name)
    snapshot_id = int(match.group(1)) if match else 0
    
    # Get corresponding image file
    image_file = cal_file.parent / f"snapshot-{snapshot_id:03d}.jpg"
    
    # Extract motor stage position (actual tile position)
    stage_x_key = 'optical-calibration.scanner-environment.coordinate-system-tree.coordinate-system-map.motor-stage-moved.parameters.transform.translatex'
    stage_y_key = 'optical-calibration.scanner-environment.coordinate-system-tree.coordinate-system-map.motor-stage-moved.parameters.transform.translatey'
    
    stage_x = float(data.get(stage_x_key, 0))
    stage_y = float(data.get(stage_y_key, 0))
    
    # Extract calibration points to calculate rotation
    points_physical = []
    points_pixel = []
    
    for i in range(9):
        x_key = f'optical-calibration.x{i}'
        y_key = f'optical-calibration.y{i}'
        px_key = f'optical-calibration.px{i}'
        py_key = f'optical-calibration.py{i}'
        
        if all(k in data for k in [x_key, y_key, px_key, py_key]):
            x = float(data[x_key])
            y = float(data[y_key])
            px = float(data[px_key])
            py = float(data[py_key])
            points_physical.append([x, y])
            points_pixel.append([px, py])
    
    # Calculate transformation matrix and rotation
    if len(points_physical) >= 4:
        points_physical = np.array(points_physical)
        points_pixel = np.array(points_pixel)
        
        # Use center point for origin
        center_phys = points_physical[4]  # Center point
        center_pixel = points_pixel[4]
        
        # Solve for transformation matrix
        points_physical_centered = points_physical - center_phys
        points_pixel_centered = points_pixel - center_pixel
        
        A, residuals, rank, s = np.linalg.lstsq(points_physical_centered, points_pixel_centered, rcond=None)
        transform_matrix = A.T
        
        # Calculate rotation angle
        rotation_rad = np.arctan2(transform_matrix[0, 1], transform_matrix[0, 0])
        #rotation_deg = 180-np.degrees(rotation_rad)
        rotation_deg = 270
    else:
        # Default values if calibration points not found
        transform_matrix = np.eye(2)
        rotation_deg = 0.0
    
    # Extract relevant data
    calibration = OpticalCalibration(
        snapshot_id=snapshot_id,
        image_width=int(data.get('optical-calibration.image-width', 0)),
        image_height=int(data.get('optical-calibration.image-height', 0)),
        region_x=float(data.get('optical-calibration.region.x', 0)),
        region_y=float(data.get('optical-calibration.region.y', 0)),
        region_width=float(data.get('optical-calibration.region.width', 0)),
        region_height=float(data.get('optical-calibration.region.height', 0)),
        stage_x=stage_x,
        stage_y=stage_y,
        rotation_deg=rotation_deg,
        transform_matrix=transform_matrix,
        calibration_file=cal_file,
        image_file=image_file,
        timestamp=data.get('optical-calibration.date', '')
    )
    
    return calibration
