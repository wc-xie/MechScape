"""
Image Downsampler Module

Utilities for generating downsampled images with coordinate metadata.
"""

import json
import pickle
import numpy as np
from pathlib import Path
from typing import Dict, Optional, Tuple
from PIL import Image


class ImageDownsampler:
    """
    Class for generating downsampled versions of merged images with metadata.
    
    Maintains coordinate system information for proper spatial referencing.
    """
    
    def __init__(self, original_image: np.ndarray, coordinate_info: Dict):
        """
        Initialize the ImageDownsampler.
        
        Args:
            original_image: The full-resolution merged image
            coordinate_info: Dictionary with coordinate transformation information
                           (from TissueImageMerger.get_coordinate_info())
        """
        self.original_image = original_image
        self.coordinate_info = coordinate_info.copy()
        self.downsampled_images: Dict[int, np.ndarray] = {}
        self.downsampled_metadata: Dict[int, Dict] = {}
    
    def downsample(self, factor: int = 10, method: str = 'lanczos') -> np.ndarray:
        """
        Generate a downsampled version of the image.
        
        Args:
            factor: Downsampling factor (e.g., 10 for 10x reduction)
            method: Resampling method ('lanczos', 'bilinear', 'nearest', 'bicubic')
            
        Returns:
            Downsampled image as numpy array
        """
        if factor <= 1:
            raise ValueError("Downsampling factor must be greater than 1")
        
        # Select PIL resampling method
        resample_methods = {
            'lanczos': Image.Resampling.LANCZOS,
            'bilinear': Image.Resampling.BILINEAR,
            'nearest': Image.Resampling.NEAREST,
            'bicubic': Image.Resampling.BICUBIC
        }
        resample = resample_methods.get(method.lower(), Image.Resampling.LANCZOS)
        
        # Calculate new size
        original_height, original_width = self.original_image.shape[:2]
        new_width = original_width // factor
        new_height = original_height // factor
        
        print(f"Downsampling from {original_width}x{original_height} to {new_width}x{new_height} (factor={factor})")
        
        # Downsample using PIL
        img_pil = Image.fromarray(self.original_image)
        downsampled_pil = img_pil.resize((new_width, new_height), resample)
        downsampled = np.array(downsampled_pil)
        
        # Store downsampled image
        self.downsampled_images[factor] = downsampled
        
        # Create metadata for this downsampled image
        metadata = self._create_metadata(factor, new_width, new_height, method)
        self.downsampled_metadata[factor] = metadata
        
        return downsampled
    
    def _create_metadata(self, factor: int, width: int, height: int, method: str) -> Dict:
        """
        Create metadata for a downsampled image.
        
        Args:
            factor: Downsampling factor
            width: Width of downsampled image in pixels
            height: Height of downsampled image in pixels
            method: Resampling method used
            
        Returns:
            Dictionary with metadata
        """
        # Calculate new pixel-to-meter ratio
        original_ratio = self.coordinate_info['pixel_to_meter_ratio']
        new_ratio = original_ratio / factor
        
        bounds_m = self.coordinate_info['canvas_bounds_meters']
        bounds_mm = self.coordinate_info['canvas_bounds_mm']

        # tips_offset_x = self.calibrations.cal[0].stage_x
        # tips_offset_y = self.calibrations.cal[0].stage_y
        
        metadata = {
            "coordinate_frame": self.coordinate_info.get(
                "coordinate_frame", "legacy-unspecified"
            ),
            "coordinate_convention": self.coordinate_info.get(
                "coordinate_convention", {}
            ),
            "downsampling_factor": factor,
            "resampling_method": method,
            "image_size_pixels": {
                "width": width,
                "height": height
            },
            "original_size_pixels": self.coordinate_info['image_size_pixels'],
            "pixel_to_meter_ratio": new_ratio,
            "meter_per_pixel": 1.0 / new_ratio,
            "mm_per_pixel": 1000.0 / new_ratio,
            "canvas_bounds_meters": bounds_m,
            "canvas_bounds_mm": bounds_mm,
            "coordinate_transform": {
                "description": "Transform from image pixels to sample-surface coordinates",
                "origin_meters": {
                    "x": bounds_m['min_x'],
                    "y": bounds_m['min_y']
                },
                "origin_mm": {
                    "x": bounds_mm['min_x'],
                    "y": bounds_mm['min_y']
                }
            }
        }

        # Include tile positions if available
        if 'tile_positions' in self.coordinate_info:
            metadata['tile_positions'] = self.coordinate_info['tile_positions']

        return metadata
    
    def pixel_to_physical(self, pixel_x: float, pixel_y: float, 
                          factor: int = 1, unit: str = 'mm') -> Tuple[float, float]:
        """
        Convert pixel coordinates to physical coordinates.
        
        Args:
            pixel_x: X coordinate in pixels
            pixel_y: Y coordinate in pixels
            factor: Downsampling factor (1 for original image)
            unit: Output unit ('m' or 'mm')
            
        Returns:
            Tuple of (physical_x, physical_y) in specified units
        """
        if factor not in self.downsampled_metadata and factor != 1:
            raise ValueError(f"No metadata for downsampling factor {factor}. Call downsample({factor}) first.")
        
        metadata = self.downsampled_metadata.get(factor, self._create_metadata(
            1, 
            self.coordinate_info['image_size_pixels']['width'],
            self.coordinate_info['image_size_pixels']['height'],
            'none'
        ))
        
        bounds = metadata['canvas_bounds_meters'] if unit == 'm' else metadata['canvas_bounds_mm']
        ratio = metadata['pixel_to_meter_ratio'] if unit == 'm' else metadata['pixel_to_meter_ratio'] / 1000
        
        physical_x = bounds['min_x'] + (pixel_x / ratio)
        physical_y = bounds['min_y'] + (pixel_y / ratio)
        
        return physical_x, physical_y
    
    def physical_to_pixel(self, physical_x: float, physical_y: float,
                          factor: int = 1, unit: str = 'mm') -> Tuple[int, int]:
        """
        Convert physical coordinates to pixel coordinates.
        
        Args:
            physical_x: X coordinate in physical units
            physical_y: Y coordinate in physical units
            factor: Downsampling factor (1 for original image)
            unit: Input unit ('m' or 'mm')
            
        Returns:
            Tuple of (pixel_x, pixel_y)
        """
        if factor not in self.downsampled_metadata and factor != 1:
            raise ValueError(f"No metadata for downsampling factor {factor}. Call downsample({factor}) first.")
        
        metadata = self.downsampled_metadata.get(factor, self._create_metadata(
            1,
            self.coordinate_info['image_size_pixels']['width'],
            self.coordinate_info['image_size_pixels']['height'],
            'none'
        ))
        
        bounds = metadata['canvas_bounds_meters'] if unit == 'm' else metadata['canvas_bounds_mm']
        ratio = metadata['pixel_to_meter_ratio'] if unit == 'm' else metadata['pixel_to_meter_ratio'] / 1000
        
        pixel_x = int((physical_x - bounds['min_x']) * ratio)
        pixel_y = int((physical_y - bounds['min_y']) * ratio)
        
        return pixel_x, pixel_y
    
    def save_downsampled(self, output_path: str, factor: int = 10, 
                        quality: int = 95, save_metadata: bool = True) -> None:
        """
        Save a downsampled image with optional metadata.
        
        Args:
            output_path: Path to save the image (without extension)
            factor: Downsampling factor
            quality: JPEG quality (1-100)
            save_metadata: Whether to save metadata as JSON
        """
        if factor not in self.downsampled_images:
            self.downsample(factor)
        
        output_path = Path(output_path)
        
        # Save image - handle paths with dots by appending extension instead of replacing
        img_path = Path(str(output_path) + '.jpg')
        img = Image.fromarray(self.downsampled_images[factor])
        img.save(img_path, quality=quality)
        print(f"Downsampled image ({factor}x) saved to: {img_path}")
        
        # Save metadata
        if save_metadata:
            json_path = Path(str(output_path) + '.json')
            with open(json_path, 'w') as f:
                json.dump(self.downsampled_metadata[factor], f, indent=2)
            print(f"Metadata saved to: {json_path}")
            
            # Also save as pickle for easier Python loading
            pkl_path = Path(str(output_path) + '.pkl')
            with open(pkl_path, 'wb') as f:
                pickle.dump({
                    'metadata': self.downsampled_metadata[factor],
                    'downsampler': self  # Save the entire downsampler object
                }, f)
            print(f"Pickle data saved to: {pkl_path}")
    
    def get_metadata(self, factor: int = 1) -> Dict:
        """
        Get metadata for a specific downsampling factor.
        
        Args:
            factor: Downsampling factor (1 for original)
            
        Returns:
            Dictionary with metadata
        """
        if factor == 1:
            return self._create_metadata(
                1,
                self.coordinate_info['image_size_pixels']['width'],
                self.coordinate_info['image_size_pixels']['height'],
                'none'
            )
        
        if factor not in self.downsampled_metadata:
            raise ValueError(f"No metadata for factor {factor}. Call downsample({factor}) first.")
        
        return self.downsampled_metadata[factor]


def load_downsampled_data(pkl_path: str) -> Tuple[ImageDownsampler, Dict]:
    """
    Load downsampled image data from pickle file.
    
    Args:
        pkl_path: Path to pickle file
        
    Returns:
        Tuple of (ImageDownsampler, metadata)
    """
    with open(pkl_path, 'rb') as f:
        data = pickle.load(f)
    
    return data['downsampler'], data['metadata']


def load_metadata(json_path: str) -> Dict:
    """
    Load metadata from JSON file.
    
    Args:
        json_path: Path to JSON metadata file
        
    Returns:
        Dictionary with metadata
    """
    with open(json_path, 'r') as f:
        return json.load(f)
