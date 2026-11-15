"""
Example: Basic Usage of BioAFM Image Merger Module

This script demonstrates basic usage of the mechscape._backends.bioafm_image_merger module
to process AFM tiling data and generate merged images.
"""

from mechscape._backends.bioafm_image_merger import process_tiling_folder
import matplotlib.pyplot as plt


def example_basic_processing():
    """Example 1: Basic processing with default settings"""
    
    # Path to your tiling folder
    tiling_folder = r"c:\OneDrive\Research\Spatial Mechanical Mapping\c-d3-kj-2\tiling-13.57.47.755"
    
    # Process the folder - this will:
    # 1. Load all calibration files
    # 2. Merge images
    # 3. Save merged image
    # 4. Generate 10x downsampled version with metadata
    merger = process_tiling_folder(
        tiling_folder,
        visualize=True,
        generate_downsample=True,
        downsample_factor=10
    )
    
    # Display the result
    plt.figure(figsize=(15, 12))
    plt.imshow(merger.merged_image)
    plt.title('Merged Tissue Image')
    plt.axis('off')
    plt.tight_layout()
    plt.show()
    
    return merger


if __name__ == "__main__":
    merger = example_basic_processing()
