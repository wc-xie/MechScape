"""
BioAFM Tissue Image Merger - Main Script

This script provides a command-line interface for processing BioAFM optical
calibration data and merging tiling images.

Now refactored to use the mechscape._backends.bioafm_image_merger module.

Author: Generated for Spatial Mechanical Mapping Research
Date: 2025-10-28
"""

import matplotlib.pyplot as plt
from pathlib import Path

# Import from the new module
from mechscape._backends.bioafm_image_merger import (
    TissueImageMerger,
    ImageDownsampler,
    process_tiling_folder
)


def main():
    """Main entry point for command-line usage."""
    import sys
    
    if len(sys.argv) > 1:
        tiling_folder = sys.argv[1]
    else:
        # Default example
        tiling_folder = r"C:\OneDrive\Research\Spatial Mechanical Mapping\bioafm-data\s-d14-kj-3\tiling-13.04.08.647"
    
    # Process tiling folder with downsampling
    merger = process_tiling_folder(
        tiling_folder, 
        visualize=True,
        generate_downsample=True,
        downsample_factor=10
    )
    
    # Display the merged image
    if merger.merged_image is not None:
        plt.figure(figsize=(15, 12))
        plt.imshow(merger.merged_image)
        plt.title('Merged Tissue Image')
        plt.axis('off')
        plt.tight_layout()
        plt.show()


if __name__ == "__main__":
    main()
