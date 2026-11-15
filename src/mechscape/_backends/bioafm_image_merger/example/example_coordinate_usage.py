"""
Example: Advanced Usage with Coordinate Transformations

This script demonstrates how to use the downsampled images with coordinate
information for integrating with other analysis scripts (e.g., AFM data).
"""

import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
import json

from mechscape._backends.bioafm_image_merger import (
    TissueImageMerger,
    ImageDownsampler,
    load_downsampled_data,
    load_metadata
)


def example_coordinate_transformations():
    """Example: Working with coordinate transformations"""
    
    # Path to your tiling folder
    tiling_folder = r"c:\OneDrive\Research\Spatial Mechanical Mapping\c-d3-kj-2\tiling-13.57.47.755"
    
    # Create merger and process images
    merger = TissueImageMerger(tiling_folder)
    merger.load_all_calibrations()
    merger.merge_images()
    
    # Get coordinate information
    coord_info = merger.get_coordinate_info()
    print("\nCoordinate Information:")
    print(f"  Pixel to meter ratio: {coord_info['pixel_to_meter_ratio']:.2f} pixels/meter")
    print(f"  Canvas bounds (mm):")
    print(f"    X: [{coord_info['canvas_bounds_mm']['min_x']:.2f}, {coord_info['canvas_bounds_mm']['max_x']:.2f}]")
    print(f"    Y: [{coord_info['canvas_bounds_mm']['min_y']:.2f}, {coord_info['canvas_bounds_mm']['max_y']:.2f}]")
    
    # Create downsampler
    downsampler = ImageDownsampler(merger.merged_image, coord_info)
    
    # Generate 10x downsampled version
    downsampled_10x = downsampler.downsample(factor=10)
    
    # Example: Convert pixel coordinates to physical coordinates
    # Let's say we have a point at pixel (1000, 1000) in the 10x downsampled image
    pixel_x, pixel_y = 1000, 1000
    physical_x_mm, physical_y_mm = downsampler.pixel_to_physical(
        pixel_x, pixel_y, factor=10, unit='mm'
    )
    print(f"\nCoordinate transformation example:")
    print(f"  Pixel ({pixel_x}, {pixel_y}) in 10x downsampled image")
    print(f"  -> Physical position: ({physical_x_mm:.3f}, {physical_y_mm:.3f}) mm")
    
    # Example: Convert physical coordinates to pixel coordinates
    # Let's say we have AFM data at position (5.0, 3.0) mm
    afm_x_mm, afm_y_mm = 5.0, 3.0
    afm_pixel_x, afm_pixel_y = downsampler.physical_to_pixel(
        afm_x_mm, afm_y_mm, factor=10, unit='mm'
    )
    print(f"\nReverse transformation example:")
    print(f"  Physical position: ({afm_x_mm:.3f}, {afm_y_mm:.3f}) mm")
    print(f"  -> Pixel ({afm_pixel_x}, {afm_pixel_y}) in 10x downsampled image")
    
    # Save downsampled image with metadata
    output_path = Path(tiling_folder).parent / "example_downsample_10x"
    downsampler.save_downsampled(str(output_path), factor=10, save_metadata=True)
    
    return downsampler


def example_load_and_use_metadata():
    """Example: Load previously saved metadata for use in other scripts"""
    
    # Path to saved metadata
    tiling_folder = r"c:\OneDrive\Research\Spatial Mechanical Mapping\c-d3-kj-2\tiling-13.57.47.755"
    metadata_path = Path(tiling_folder).parent / "example_downsample_10x.json"
    
    if not metadata_path.exists():
        print(f"Metadata file not found: {metadata_path}")
        print("Run example_coordinate_transformations() first to generate it.")
        return None
    
    # Load metadata
    metadata = load_metadata(str(metadata_path))
    
    print("\nLoaded Metadata:")
    print(f"  Downsampling factor: {metadata['downsampling_factor']}x")
    print(f"  Image size: {metadata['image_size_pixels']['width']} x {metadata['image_size_pixels']['height']} pixels")
    print(f"  Resolution: {metadata['mm_per_pixel']:.4f} mm/pixel")
    print(f"  Physical bounds (mm):")
    print(f"    X: [{metadata['canvas_bounds_mm']['min_x']:.2f}, {metadata['canvas_bounds_mm']['max_x']:.2f}]")
    print(f"    Y: [{metadata['canvas_bounds_mm']['min_y']:.2f}, {metadata['canvas_bounds_mm']['max_y']:.2f}]")
    
    # Use metadata to convert coordinates (without needing the full downsampler object)
    def simple_physical_to_pixel(phys_x_mm, phys_y_mm, metadata):
        """Simple conversion function using just metadata"""
        bounds = metadata['canvas_bounds_mm']
        mm_per_pixel = metadata['mm_per_pixel']
        
        pixel_x = int((phys_x_mm - bounds['min_x']) / mm_per_pixel)
        pixel_y = int((phys_y_mm - bounds['min_y']) / mm_per_pixel)
        
        return pixel_x, pixel_y
    
    # Example usage
    afm_positions_mm = [(5.0, 3.0), (6.5, 4.2), (3.1, 2.8)]
    
    print("\nConverting AFM positions to image pixels:")
    for afm_x, afm_y in afm_positions_mm:
        px, py = simple_physical_to_pixel(afm_x, afm_y, metadata)
        print(f"  AFM ({afm_x:.1f}, {afm_y:.1f}) mm -> Pixel ({px}, {py})")
    
    return metadata


def example_overlay_afm_data():
    """Example: Overlay AFM measurement positions on tissue image"""
    
    # This would be your actual AFM data
    # For demonstration, let's create some random positions
    np.random.seed(42)
    
    # Simulated AFM positions in mm (relative to stage origin)
    afm_positions_mm = np.random.uniform(2, 8, size=(20, 2))
    afm_youngs_modulus = np.random.uniform(1, 10, size=20)  # kPa
    
    # Load the downsampled image
    tiling_folder = r"c:\OneDrive\Research\Spatial Mechanical Mapping\c-d3-kj-2\tiling-13.57.47.755"
    image_path = Path(tiling_folder).parent / "example_downsample_10x.jpg"
    metadata_path = Path(tiling_folder).parent / "example_downsample_10x.json"
    
    if not image_path.exists() or not metadata_path.exists():
        print("Downsampled image or metadata not found.")
        print("Run example_coordinate_transformations() first.")
        return
    
    # Load image and metadata
    from PIL import Image
    img = np.array(Image.open(image_path))
    metadata = load_metadata(str(metadata_path))
    
    # Convert AFM positions to pixel coordinates
    def physical_to_pixel(phys_x_mm, phys_y_mm, metadata):
        bounds = metadata['canvas_bounds_mm']
        mm_per_pixel = metadata['mm_per_pixel']
        pixel_x = int((phys_x_mm - bounds['min_x']) / mm_per_pixel)
        pixel_y = int((phys_y_mm - bounds['min_y']) / mm_per_pixel)
        return pixel_x, pixel_y
    
    pixel_positions = [
        physical_to_pixel(pos[0], pos[1], metadata) 
        for pos in afm_positions_mm
    ]
    
    # Create overlay visualization
    fig, ax = plt.subplots(figsize=(15, 12))
    ax.imshow(img)
    
    # Plot AFM measurement positions colored by Young's modulus
    scatter = ax.scatter(
        [p[0] for p in pixel_positions],
        [p[1] for p in pixel_positions],
        c=afm_youngs_modulus,
        s=100,
        cmap='viridis',
        edgecolors='white',
        linewidths=2,
        alpha=0.8
    )
    
    plt.colorbar(scatter, ax=ax, label="Young's Modulus (kPa)")
    ax.set_title('AFM Measurements Overlaid on Tissue Image (10x downsampled)')
    ax.axis('off')
    plt.tight_layout()
    plt.show()


def main():
    """Run all examples"""
    print("="*60)
    print("Example 1: Coordinate Transformations")
    print("="*60)
    downsampler = example_coordinate_transformations()
    
    print("\n" + "="*60)
    print("Example 2: Loading and Using Metadata")
    print("="*60)
    metadata = example_load_and_use_metadata()
    
    print("\n" + "="*60)
    print("Example 3: Overlay AFM Data on Tissue Image")
    print("="*60)
    example_overlay_afm_data()


if __name__ == "__main__":
    main()
