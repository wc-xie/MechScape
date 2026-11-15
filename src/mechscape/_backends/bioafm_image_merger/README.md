# BioAFM Image Merger Module

A Python package for processing BioAFM optical calibration data and merging tiling images to generate complete tissue images with proper spatial positioning and coordinate information.

## Features

- **Optical Calibration Parsing**: Automatically parse JPK optical calibration files
- **Image Merging**: Merge tiling images with proper spatial alignment
- **GPU Acceleration**: Optional CuPy support for faster processing
- **Coordinate System**: Full coordinate transformation between pixel and physical space
- **Downsampling**: Generate downsampled images (e.g., 10x) with preserved coordinate metadata
- **Metadata Export**: JSON and pickle format for easy integration with other scripts

## Module Structure

```
bioafm_image_merger/
├── __init__.py          # Package initialization
├── calibration.py       # Optical calibration parsing
├── merger.py            # Image merging functionality
├── downsampler.py       # Downsampling with coordinate info
└── utils.py             # Utility functions
```

## Installation

### Prerequisites

```bash
pip install numpy pillow matplotlib
```

### Optional (for GPU acceleration)

```bash
pip install cupy-cuda11x  # Replace with your CUDA version
```

## Quick Start

### Basic Usage

```python
from bioafm_image_merger import process_tiling_folder

# Process a tiling folder
merger = process_tiling_folder(
    tiling_folder="path/to/your/tiling/folder",
    visualize=True,
    generate_downsample=True,
    downsample_factor=10
)
```

### Advanced Usage with Coordinate Transformations

```python
from bioafm_image_merger import TissueImageMerger, ImageDownsampler

# Create merger
merger = TissueImageMerger("path/to/tiling/folder")
merger.load_all_calibrations()
merger.merge_images()

# Get coordinate information
coord_info = merger.get_coordinate_info()

# Create downsampler
downsampler = ImageDownsampler(merger.merged_image, coord_info)
downsampled = downsampler.downsample(factor=10)

# Convert between pixel and physical coordinates
physical_x, physical_y = downsampler.pixel_to_physical(
    pixel_x=1000, pixel_y=1000, factor=10, unit='mm'
)

pixel_x, pixel_y = downsampler.physical_to_pixel(
    physical_x=5.0, physical_y=3.0, factor=10, unit='mm'
)

# Save with metadata
downsampler.save_downsampled("output_path", factor=10, save_metadata=True)
```

### Using Saved Metadata in Other Scripts

```python
from bioafm_image_merger import load_metadata
from PIL import Image
import numpy as np

# Load downsampled image and metadata
img = np.array(Image.open("downsample_10x.jpg"))
metadata = load_metadata("downsample_10x.json")

# Convert AFM positions to image pixels
def afm_to_pixel(afm_x_mm, afm_y_mm, metadata):
    bounds = metadata['canvas_bounds_mm']
    mm_per_pixel = metadata['mm_per_pixel']
    
    pixel_x = int((afm_x_mm - bounds['min_x']) / mm_per_pixel)
    pixel_y = int((afm_y_mm - bounds['min_y']) / mm_per_pixel)
    
    return pixel_x, pixel_y

# Use in your analysis
afm_positions = [(5.0, 3.0), (6.5, 4.2)]  # mm
pixel_positions = [afm_to_pixel(x, y, metadata) for x, y in afm_positions]
```

## API Reference

### TissueImageMerger

Main class for merging tiling images.

**Methods:**
- `load_all_calibrations()`: Load optical calibration files
- `merge_images()`: Merge all tiles into single image
- `save_merged_image(path)`: Save merged image
- `get_coordinate_info()`: Get coordinate system information
- `visualize_tile_positions()`: Visualize tile layout
- `get_summary()`: Get summary statistics

### ImageDownsampler

Class for generating downsampled images with coordinate metadata.

**Methods:**
- `downsample(factor, method)`: Generate downsampled image
- `pixel_to_physical(x, y, factor, unit)`: Convert pixel to physical coords
- `physical_to_pixel(x, y, factor, unit)`: Convert physical to pixel coords
- `save_downsampled(path, factor)`: Save downsampled image with metadata
- `get_metadata(factor)`: Get metadata for specific factor

### Utility Functions

- `process_tiling_folder(folder, ...)`: One-line processing function
- `load_metadata(json_path)`: Load metadata from JSON
- `load_downsampled_data(pkl_path)`: Load full downsampler from pickle

## Coordinate System

The module maintains full coordinate transformation information:

- **Pixel coordinates**: Image space (0,0) at top-left
- **Physical coordinates**: Stage space in meters or millimeters
- **Resolution**: Pixels per meter maintained throughout transformations
- **Bounds**: Physical bounds of the merged canvas

### Metadata Structure

```json
{
  "downsampling_factor": 10,
  "image_size_pixels": {"width": 1000, "height": 800},
  "pixel_to_meter_ratio": 1000.0,
  "mm_per_pixel": 0.01,
  "canvas_bounds_mm": {
    "min_x": 0.0,
    "max_x": 10.0,
    "min_y": 0.0,
    "max_y": 8.0
  },
  "coordinate_transform": {
    "origin_mm": {"x": 0.0, "y": 0.0}
  }
}
```

## Examples

See the example scripts for detailed usage:

- `example_basic_usage.py`: Basic processing workflow
- `example_coordinate_usage.py`: Advanced coordinate transformations
  - Coordinate transformations
  - Loading and using metadata
  - Overlaying AFM data on tissue images

## Command Line Usage

You can also use the main script from command line:

```bash
python tissue_image_merger.py "path/to/tiling/folder"
```

This will:
1. Process the tiling folder
2. Generate merged image
3. Create 10x downsampled version with metadata
4. Display visualizations

## Notes

- **Rotation Correction**: Currently hardcoded to 270° for specific setup
- **Overlap Handling**: Default is 'average' for overlapping regions
- **GPU Acceleration**: Automatically detected and enabled if CuPy is available
- **Output Format**: JPEG with quality=95 (configurable)

## Integration with AFM Analysis

The downsampled images and metadata are specifically designed for integration with AFM data analysis:

1. Use 10x downsampled images for visualization (reduces file size)
2. Load metadata to convert AFM stage positions to image pixels
3. Overlay mechanical property maps on tissue images
4. Create spatial correlation analyses

## Author

Generated for Spatial Mechanical Mapping Research  
Date: 2025-10-28

## License

For research use.
