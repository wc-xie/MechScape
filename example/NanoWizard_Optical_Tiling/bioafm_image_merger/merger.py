"""
Image Merger Module

Main module for merging tiling images from BioAFM data.
"""

import numpy as np
from pathlib import Path
from typing import List, Dict, Tuple, Optional
from PIL import Image
import matplotlib.pyplot as plt

from .calibration import OpticalCalibration, parse_calibration_file

# Try to import CuPy for GPU acceleration
try:
    import cupy as cp
    GPU_AVAILABLE = True
except ImportError:
    cp = None
    GPU_AVAILABLE = False


class TissueImageMerger:
    """
    Main class for merging tiling images from BioAFM data.
    
    This class processes optical calibration files (.jpk-opt-cal) and their
    corresponding snapshot images (.jpg) to create a merged tissue image.
    
    Supports GPU acceleration via CuPy for faster image merging.
    """
    
    def __init__(self, tiling_folder: str, use_gpu: bool = True):
        """
        Initialize the TissueImageMerger.
        
        Args:
            tiling_folder: Path to the tiling folder containing optical calibration
                          files and snapshot images
            use_gpu: Whether to use GPU acceleration if available. Default is True.
        """
        self.tiling_folder = Path(tiling_folder)
        if not self.tiling_folder.exists():
            raise ValueError(f"Tiling folder does not exist: {tiling_folder}")
        
        self.calibrations: List[OpticalCalibration] = []
        self.merged_image: Optional[np.ndarray] = None
        self.pixel_to_meter_ratio: Optional[float] = None
        self.use_gpu = use_gpu and GPU_AVAILABLE
        self.canvas_bounds: Optional[Tuple[float, float, float, float]] = None
        
        if self.use_gpu:
            print("GPU acceleration enabled for image merging")
    
    def load_all_calibrations(self) -> None:
        """
        Load all optical calibration files from the tiling folder.
        """
        cal_files = sorted(self.tiling_folder.glob('optical-calibration-*.jpk-opt-cal'))
        
        print(f"Found {len(cal_files)} calibration files in {self.tiling_folder.name}")
        
        for cal_file in cal_files:
            try:
                calibration = parse_calibration_file(cal_file)
                if calibration.image_file.exists():
                    self.calibrations.append(calibration)
                else:
                    print(f"Warning: Image file not found for {cal_file.name}")
            except Exception as e:
                print(f"Error parsing {cal_file.name}: {e}")
        
        self.calibrations.sort(key=lambda x: x.snapshot_id)
        print(f"Successfully loaded {len(self.calibrations)} calibrations with images")
    
    def calculate_canvas_size(self) -> Tuple[float, float, float, float]:
        """
        Calculate the canvas size needed to fit all images.
        Uses motor stage positions combined with camera field of view size.
        
        Returns:
            Tuple of (min_x, max_x, min_y, max_y) in meters
        """
        if not self.calibrations:
            raise ValueError("No calibrations loaded")
        
        # Calculate bounds using stage position + field of view offset
        # The stage_x,y is the center position, and region gives the camera FOV
        min_x = min(cal.stage_x + cal.region_x for cal in self.calibrations)
        max_x = max(cal.stage_x + cal.region_x + cal.region_width for cal in self.calibrations)
        min_y = min(cal.stage_y + cal.region_y for cal in self.calibrations)
        max_y = max(cal.stage_y + cal.region_y + cal.region_height for cal in self.calibrations)
        
        self.canvas_bounds = (min_x, max_x, min_y, max_y)
        return min_x, max_x, min_y, max_y
    
    def merge_images(self, output_resolution: Optional[float] = None,
                     overlap_handling: str = 'average',
                     apply_rotation: bool = True) -> np.ndarray:
        """
        Merge all tiling images into a single image.
        
        Args:
            output_resolution: Desired resolution in pixels per meter. If None,
                             uses the resolution of the first image.
            overlap_handling: How to handle overlapping regions:
                            'average' - average the pixel values
                            'first' - keep the first image's pixels
                            'last' - keep the last image's pixels
            apply_rotation: Whether to apply rotation correction to each tile
                            
        Returns:
            Merged image as numpy array
        """
        if not self.calibrations:
            raise ValueError("No calibrations loaded. Call load_all_calibrations() first.")
        
        # Calculate canvas bounds
        min_x, max_x, min_y, max_y = self.calculate_canvas_size()
        
        # Calculate resolution
        first_cal = self.calibrations[0]
        if output_resolution is None:
            # Use resolution from first image
            self.pixel_to_meter_ratio = first_cal.image_width / first_cal.region_width
        else:
            self.pixel_to_meter_ratio = output_resolution
        
        # Calculate canvas size in pixels
        canvas_width = int((max_x - min_x) * self.pixel_to_meter_ratio)
        canvas_height = int((max_y - min_y) * self.pixel_to_meter_ratio)
        
        print(f"\nCanvas size: {canvas_width} x {canvas_height} pixels")
        print(f"Physical size: {(max_x - min_x)*1000:.2f} x {(max_y - min_y)*1000:.2f} mm")
        print(f"Resolution: {self.pixel_to_meter_ratio:.2f} pixels/meter")
        
        # Initialize canvas (with GPU fallback handling)
        if self.use_gpu:
            try:
                print("Attempting to use GPU acceleration...")
                if overlap_handling == 'average':
                    canvas_sum = cp.zeros((canvas_height, canvas_width, 3), dtype=cp.float64)
                    canvas_count = cp.zeros((canvas_height, canvas_width), dtype=cp.float64)
                else:
                    canvas_sum = cp.zeros((canvas_height, canvas_width, 3), dtype=cp.uint8)
                print("GPU memory allocated successfully")
            except Exception as e:
                print(f"GPU memory allocation failed: {e}")
                print("Falling back to CPU processing...")
                self.use_gpu = False
                if overlap_handling == 'average':
                    canvas_sum = np.zeros((canvas_height, canvas_width, 3), dtype=np.float64)
                    canvas_count = np.zeros((canvas_height, canvas_width), dtype=np.float64)
                else:
                    canvas_sum = np.zeros((canvas_height, canvas_width, 3), dtype=np.uint8)
        else:
            print("Using CPU processing")
            if overlap_handling == 'average':
                canvas_sum = np.zeros((canvas_height, canvas_width, 3), dtype=np.float64)
                canvas_count = np.zeros((canvas_height, canvas_width), dtype=np.float64)
            else:
                canvas_sum = np.zeros((canvas_height, canvas_width, 3), dtype=np.uint8)
        
        # Place each image on the canvas
        for i, cal in enumerate(self.calibrations):
            if not cal.image_file.exists():
                print(f"Skipping {cal.snapshot_id}: image file not found")
                continue
            
            # Load image
            img = Image.open(cal.image_file)
            img_array = np.array(img)
            
            # Apply rotation if requested
            if apply_rotation and abs(cal.rotation_deg) > 0.1:
                img_pil = Image.fromarray(img_array)
                # Rotate to correct orientation (negative because we're undoing the rotation)
                img_pil = img_pil.rotate(-cal.rotation_deg, expand=True, resample=Image.Resampling.BICUBIC)
                
                # Flip horizontally to correct mirroring
                # This is because the camera coordinate system is flipped relative to stage
                img_pil = img_pil.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                
                img_array = np.array(img_pil)
            
            # Calculate position on canvas using stage position + camera FOV offset
            x_offset = int((cal.stage_x + cal.region_x - min_x) * self.pixel_to_meter_ratio)
            y_offset = int((cal.stage_y + cal.region_y - min_y) * self.pixel_to_meter_ratio)
            
            # Calculate target size (camera field of view)
            target_width = int(cal.region_width * self.pixel_to_meter_ratio)
            target_height = int(cal.region_height * self.pixel_to_meter_ratio)
            
            # Resize image if needed
            if img_array.shape[1] != target_width or img_array.shape[0] != target_height:
                img_resized = Image.fromarray(img_array).resize(
                    (target_width, target_height), 
                    Image.Resampling.LANCZOS
                )
                img_array = np.array(img_resized)
            
            # Convert to GPU array if using GPU (with fallback)
            if self.use_gpu:
                try:
                    img_gpu = cp.array(img_array)
                except Exception as e:
                    if i == 0:  # Only print warning once
                        print(f"GPU array conversion failed: {e}")
                        print("Falling back to CPU for remaining operations...")
                    self.use_gpu = False
                    # Convert existing GPU arrays to CPU
                    if overlap_handling == 'average':
                        canvas_sum = cp.asnumpy(canvas_sum)
                        canvas_count = cp.asnumpy(canvas_count)
                    else:
                        canvas_sum = cp.asnumpy(canvas_sum)
                    img_gpu = img_array
            else:
                img_gpu = img_array
            
            # Place on canvas
            y1 = max(0, y_offset)
            y2 = min(canvas_height, y_offset + target_height)
            x1 = max(0, x_offset)
            x2 = min(canvas_width, x_offset + target_width)
            
            img_y1 = max(0, -y_offset)
            img_y2 = img_y1 + (y2 - y1)
            img_x1 = max(0, -x_offset)
            img_x2 = img_x1 + (x2 - x1)
            
            if overlap_handling == 'average':
                canvas_sum[y1:y2, x1:x2] += img_gpu[img_y1:img_y2, img_x1:img_x2]
                canvas_count[y1:y2, x1:x2] += 1
            elif overlap_handling == 'last':
                canvas_sum[y1:y2, x1:x2] = img_gpu[img_y1:img_y2, img_x1:img_x2]
            elif overlap_handling == 'first':
                mask = canvas_count[y1:y2, x1:x2] == 0
                canvas_sum[y1:y2, x1:x2][mask] = img_gpu[img_y1:img_y2, img_x1:img_x2][mask]
                if overlap_handling == 'first':
                    canvas_count[y1:y2, x1:x2] = 1
            
            if (i + 1) % 10 == 0:
                print(f"Processed {i + 1}/{len(self.calibrations)} images")
        
        # Finalize merged image
        if overlap_handling == 'average':
            # Avoid division by zero
            canvas_count[canvas_count == 0] = 1
            if self.use_gpu:
                merged = (canvas_sum / canvas_count[:, :, cp.newaxis]).astype(cp.uint8)
                self.merged_image = cp.asnumpy(merged)  # Convert back to CPU
            else:
                self.merged_image = (canvas_sum / canvas_count[:, :, np.newaxis]).astype(np.uint8)
        else:
            if self.use_gpu:
                self.merged_image = cp.asnumpy(canvas_sum)  # Convert back to CPU
            else:
                self.merged_image = canvas_sum
        
        print(f"\nMerge complete! Final image size: {self.merged_image.shape}")
        return self.merged_image
    
    def save_merged_image(self, output_path: str, quality: int = 95) -> None:
        """
        Save the merged image to a file.
        
        Args:
            output_path: Path to save the merged image
            quality: JPEG quality (1-100) if saving as JPEG
        """
        if self.merged_image is None:
            raise ValueError("No merged image available. Call merge_images() first.")
        
        img = Image.fromarray(self.merged_image)
        img.save(output_path, quality=quality)
        print(f"Merged image saved to: {output_path}")
    
    def visualize_tile_positions(self, figsize: Tuple[int, int] = (12, 10)) -> None:
        """
        Visualize the positions of all tiles on a plot.
        Shows actual stage positions with camera field of view.
        
        Args:
            figsize: Figure size for the plot
        """
        if not self.calibrations:
            raise ValueError("No calibrations loaded")
        
        fig, ax = plt.subplots(figsize=figsize)
        
        # Get bounds for proper axis limits
        min_x, max_x, min_y, max_y = self.calculate_canvas_size()
        
        # Plot each tile as a rectangle
        for cal in self.calibrations:
            # Use actual stage position (center of tile) and draw camera FOV rectangle
            # The stage position is the center, so offset by half the FOV size
            rect = plt.Rectangle(
                ((cal.stage_x + cal.region_x) * 1000, (cal.stage_y + cal.region_y) * 1000),  # Convert to mm
                cal.region_width * 1000,
                cal.region_height * 1000,
                fill=False,
                edgecolor='blue',
                linewidth=1,
                alpha=0.7
            )
            ax.add_patch(rect)
            
            # Add stage center position marker
            ax.plot(cal.stage_x * 1000, cal.stage_y * 1000, 'ro', markersize=3, alpha=0.5)
            
            # Add snapshot ID as text at tile center
            center_x = (cal.stage_x + cal.region_x + cal.region_width / 2) * 1000
            center_y = (cal.stage_y + cal.region_y + cal.region_height / 2) * 1000
            ax.text(center_x, center_y, str(cal.snapshot_id),
                   ha='center', va='center', fontsize=6, color='red', weight='bold')
        
        # Set axis limits with some padding
        padding = 0.5  # 0.5 mm padding
        ax.set_xlim(min_x * 1000 - padding, max_x * 1000 + padding)
        ax.set_ylim(min_y * 1000 - padding, max_y * 1000 + padding)
        
        ax.set_xlabel('X Position (mm)')
        ax.set_ylabel('Y Position (mm)')
        ax.set_title(f'Tile Positions - {self.tiling_folder.name}\n{len(self.calibrations)} tiles')
        ax.set_aspect('equal')
        ax.grid(True, alpha=0.3)
        plt.tight_layout()
        plt.show()
    
    def get_summary(self) -> Dict:
        """
        Get a summary of the tiling data.
        
        Returns:
            Dictionary with summary information
        """
        if not self.calibrations:
            return {"error": "No calibrations loaded"}
        
        min_x, max_x, min_y, max_y = self.calculate_canvas_size()
        
        return {
            "tiling_folder": str(self.tiling_folder),
            "num_tiles": len(self.calibrations),
            "physical_size_mm": {
                "width": (max_x - min_x) * 1000,
                "height": (max_y - min_y) * 1000
            },
            "tile_size_mm": {
                "width": self.calibrations[0].region_width * 1000,
                "height": self.calibrations[0].region_height * 1000
            },
            "image_resolution": {
                "width": self.calibrations[0].image_width,
                "height": self.calibrations[0].image_height
            },
            "snapshot_range": {
                "first": self.calibrations[0].snapshot_id,
                "last": self.calibrations[-1].snapshot_id
            }
        }
    
    def get_coordinate_info(self) -> Dict:
        """
        Get coordinate system information for the merged image.
        
        Returns:
            Dictionary with coordinate transformation information
        """
        if self.merged_image is None or self.canvas_bounds is None:
            raise ValueError("No merged image available. Call merge_images() first.")
        
        min_x, max_x, min_y, max_y = self.canvas_bounds
        
        return {
            "pixel_to_meter_ratio": self.pixel_to_meter_ratio,
            "canvas_bounds_meters": {
                "min_x": min_x,
                "max_x": max_x,
                "min_y": min_y,
                "max_y": max_y
            },
            "canvas_bounds_mm": {
                "min_x": min_x * 1000,
                "max_x": max_x * 1000,
                "min_y": min_y * 1000,
                "max_y": max_y * 1000
            },
            "image_size_pixels": {
                "width": self.merged_image.shape[1],
                "height": self.merged_image.shape[0]
            }
        }
