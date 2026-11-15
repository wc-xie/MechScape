"""
Utility Functions Module

Helper functions for processing tiling folders and common operations.
"""

from pathlib import Path
from typing import Optional
import matplotlib.pyplot as plt

from .merger import TissueImageMerger
from .downsampler import ImageDownsampler


def process_tiling_folder(tiling_folder: str, 
                          output_path: Optional[str] = None,
                          visualize: bool = True,
                          generate_downsample: bool = True,
                          downsample_factor: int = 10) -> TissueImageMerger:
    """
    Convenience function to process a tiling folder and generate merged image.
    
    Args:
        tiling_folder: Path to the tiling folder
        output_path: Optional path to save the merged image. If None, generates
                    a default name based on the folder name.
        visualize: Whether to show visualization of tile positions
        generate_downsample: Whether to generate downsampled version
        downsample_factor: Downsampling factor (default: 10)
        
    Returns:
        TissueImageMerger instance with merged image
    """
    merger = TissueImageMerger(tiling_folder)
    
    print(f"\n{'='*60}")
    print(f"Processing: {Path(tiling_folder).name}")
    print(f"{'='*60}\n")
    
    # Load calibrations
    merger.load_all_calibrations()
    
    # Print summary
    summary = merger.get_summary()
    print("\nSummary:")
    print(f"  Number of tiles: {summary['num_tiles']}")
    print(f"  Physical size: {summary['physical_size_mm']['width']:.2f} x "
          f"{summary['physical_size_mm']['height']:.2f} mm")
    print(f"  Tile size: {summary['tile_size_mm']['width']:.2f} x "
          f"{summary['tile_size_mm']['height']:.2f} mm")
    print(f"  Image resolution: {summary['image_resolution']['width']} x "
          f"{summary['image_resolution']['height']} pixels")
    
    # Print rotation information
    if merger.calibrations:
        first_rotation = merger.calibrations[0].rotation_deg
        print(f"  Rotation: {first_rotation:.2f}°")
    
    # Visualize tile positions
    if visualize:
        merger.visualize_tile_positions()
    
    # Merge images
    print("\nMerging images...")
    merger.merge_images(overlap_handling='average')
    
    # Save merged image
    if output_path is None:
        folder_name = Path(tiling_folder).name
        output_path = Path(tiling_folder).parent / f"{folder_name}_merged.jpg"
    
    merger.save_merged_image(str(output_path))
    
    # Generate downsampled version
    if generate_downsample:
        print(f"\nGenerating {downsample_factor}x downsampled image...")
        coord_info = merger.get_coordinate_info()
        downsampler = ImageDownsampler(merger.merged_image, coord_info)
        
        # Create downsample output path - remove .jpg extension properly
        output_path_obj = Path(output_path)
        base_name = output_path_obj.name.replace('.jpg', '').replace('.jpeg', '')
        downsample_path = output_path_obj.parent / f"{base_name}_downsample_{downsample_factor}x"
        downsampler.save_downsampled(str(downsample_path), factor=downsample_factor)
        
        print(f"\nDownsampled image info:")
        metadata = downsampler.get_metadata(downsample_factor)
        print(f"  Size: {metadata['image_size_pixels']['width']} x {metadata['image_size_pixels']['height']} pixels")
        print(f"  Resolution: {metadata['mm_per_pixel']:.4f} mm/pixel")
    
    return merger


def display_merged_image(merger: TissueImageMerger, figsize=(15, 12)):
    """
    Display the merged image.
    
    Args:
        merger: TissueImageMerger instance with merged image
        figsize: Figure size for display
    """
    if merger.merged_image is None:
        raise ValueError("No merged image available")
    
    plt.figure(figsize=figsize)
    plt.imshow(merger.merged_image)
    plt.title('Merged Tissue Image')
    plt.axis('off')
    plt.tight_layout()
    plt.show()
