# BioAFM Image Merger - Module Reconstruction Summary

## Overview

The `tissue_image_merger.py` script has been successfully reconstructed as a proper Python module with enhanced functionality for generating downsampled images with coordinate information.

## Module Structure

```
bioafm_image_merger/
├── __init__.py              # Package initialization and exports
├── calibration.py           # Optical calibration parsing (OpticalCalibration dataclass)
├── merger.py                # Image merging (TissueImageMerger class)
├── downsampler.py           # Downsampling with metadata (ImageDownsampler class)
├── utils.py                 # Utility functions
└── README.md                # Comprehensive documentation
```

## Key Features Added

### 1. **10X Downsampling with Coordinate Metadata**
   - Generate downsampled images at any factor (default: 10x)
   - Preserve complete coordinate transformation information
   - Export metadata in JSON format for easy use in other scripts
   - Export pickle format for Python-native loading

### 2. **Coordinate System Management**
   - Convert between pixel and physical coordinates (mm or meters)
   - Maintain resolution information across downsampling
   - Track physical bounds of the merged canvas
   - Support bidirectional coordinate transformations

### 3. **Metadata Export**
   The metadata includes:
   - Downsampling factor
   - Image dimensions (pixels)
   - Resolution (pixel-to-meter ratio, mm per pixel)
   - Physical bounds (min/max x/y in mm and meters)
   - Coordinate transformation parameters

### 4. **Integration-Ready Design**
   - Clean API for use in other analysis scripts
   - Helper class `AFMImageIntegrator` for AFM data overlay
   - Functions to load saved metadata without full module
   - Easy coordinate conversion for spatial correlations

## Files Created

### Core Module Files
1. **bioafm_image_merger/__init__.py** - Package initialization
2. **bioafm_image_merger/calibration.py** - Calibration parsing
3. **bioafm_image_merger/merger.py** - Image merging core
4. **bioafm_image_merger/downsampler.py** - Downsampling with metadata
5. **bioafm_image_merger/utils.py** - Utility functions
6. **bioafm_image_merger/README.md** - Full documentation

### Updated Main Script
7. **tissue_image_merger.py** - Now imports from the module

### Example Scripts
8. **example_basic_usage.py** - Basic workflow example
9. **example_coordinate_usage.py** - Advanced coordinate transformations
10. **example_afm_integration.py** - Complete AFM data integration example

## Usage Examples

### Quick Start (Single Line)
```python
from bioafm_image_merger import process_tiling_folder

merger = process_tiling_folder(
    "path/to/tiling/folder",
    visualize=True,
    generate_downsample=True,
    downsample_factor=10
)
```

### For Other Scripts (Using Saved Metadata)
```python
from bioafm_image_merger import load_metadata
from PIL import Image
import numpy as np

# Load downsampled image and metadata
img = np.array(Image.open("tissue_merged_downsample_10x.jpg"))
metadata = load_metadata("tissue_merged_downsample_10x.json")

# Convert AFM position to image pixel
def afm_to_pixel(afm_x_mm, afm_y_mm):
    bounds = metadata['canvas_bounds_mm']
    mm_per_pixel = metadata['mm_per_pixel']
    pixel_x = int((afm_x_mm - bounds['min_x']) / mm_per_pixel)
    pixel_y = int((afm_y_mm - bounds['min_y']) / mm_per_pixel)
    return pixel_x, pixel_y

# Use it
pixel_x, pixel_y = afm_to_pixel(5.0, 3.0)  # AFM at (5mm, 3mm)
```

### Advanced Integration
```python
from example_afm_integration import AFMImageIntegrator

# Create integrator
integrator = AFMImageIntegrator(
    "tissue_merged_downsample_10x.jpg",
    "tissue_merged_downsample_10x.json"
)

# Overlay AFM measurements
integrator.overlay_measurements(
    positions_mm=afm_positions,  # Nx2 array
    values=youngs_modulus,       # N array
    title="Young's Modulus Map",
    value_label="E (kPa)",
    cmap='viridis'
)

# Create heatmap
integrator.create_heatmap_overlay(
    positions_mm=afm_positions,
    values=youngs_modulus,
    alpha=0.6,
    interpolation='cubic'
)
```

## Output Files Generated

When processing a tiling folder, the following files are created:

```
folder_name_merged.jpg                    # Full resolution merged image
folder_name_merged_downsample_10x.jpg     # 10x downsampled image
folder_name_merged_downsample_10x.json    # Coordinate metadata (JSON)
folder_name_merged_downsample_10x.pkl     # Complete data (pickle)
```

## Metadata JSON Structure

```json
{
  "downsampling_factor": 10,
  "resampling_method": "lanczos",
  "image_size_pixels": {
    "width": 2000,
    "height": 1600
  },
  "original_size_pixels": {
    "width": 20000,
    "height": 16000
  },
  "pixel_to_meter_ratio": 100000.0,
  "meter_per_pixel": 1e-05,
  "mm_per_pixel": 0.01,
  "canvas_bounds_meters": {
    "min_x": 0.0,
    "max_x": 0.02,
    "min_y": 0.0,
    "max_y": 0.016
  },
  "canvas_bounds_mm": {
    "min_x": 0.0,
    "max_x": 20.0,
    "min_y": 0.0,
    "max_y": 16.0
  },
  "coordinate_transform": {
    "description": "Transform from pixel coordinates to physical coordinates",
    "origin_meters": {"x": 0.0, "y": 0.0},
    "origin_mm": {"x": 0.0, "y": 0.0}
  }
}
```

## Integration with Existing Workflow

### For AFM Data Analysis Scripts

```python
# At the start of your AFM analysis script:
from bioafm_image_merger import load_metadata
from PIL import Image
import numpy as np

# Load tissue image context
tissue_img = np.array(Image.open("path/to/downsample_10x.jpg"))
tissue_metadata = load_metadata("path/to/downsample_10x.json")

# Your AFM data processing...
afm_positions = load_your_afm_data()  # Returns positions in mm

# Convert to image coordinates
def afm_to_image(x_mm, y_mm):
    bounds = tissue_metadata['canvas_bounds_mm']
    pix_per_mm = 1.0 / tissue_metadata['mm_per_pixel']
    px = int((x_mm - bounds['min_x']) * pix_per_mm)
    py = int((y_mm - bounds['min_y']) * pix_per_mm)
    return px, py

# Visualize AFM data on tissue
import matplotlib.pyplot as plt
plt.figure(figsize=(15, 12))
plt.imshow(tissue_img)
# Plot your AFM measurements...
plt.show()
```

## Benefits of Module Structure

1. **Reusability**: Import and use in any script
2. **Maintainability**: Organized, modular code
3. **Extensibility**: Easy to add new features
4. **Documentation**: Comprehensive docstrings and README
5. **Type Safety**: Clear type hints throughout
6. **Testing**: Module structure facilitates unit testing
7. **Distribution**: Can be packaged and shared easily

## Command Line Usage

The main script still works from command line:

```bash
python tissue_image_merger.py "path/to/tiling/folder"
```

Or with Python:
```bash
python -m bioafm_image_merger "path/to/tiling/folder"
```

## Next Steps

1. **Test the module** with your actual tiling data
2. **Integrate with AFM scripts** using the metadata
3. **Customize** the `AFMImageIntegrator` for your specific needs
4. **Adjust** downsampling factors if needed (5x, 20x, etc.)
5. **Extend** with additional features as needed

## Notes

- GPU acceleration is automatically detected and used if CuPy is available
- Rotation is currently hardcoded to 270° (can be modified in calibration.py)
- Default downsampling is 10x (adjustable via parameter)
- Coordinate system origin is at the minimum stage position
- All coordinate transformations maintain sub-pixel accuracy

## Support

See the example scripts for detailed usage patterns:
- `example_basic_usage.py` - Quick start
- `example_coordinate_usage.py` - Coordinate transformations
- `example_afm_integration.py` - Full AFM integration workflow

Refer to `bioafm_image_merger/README.md` for complete API documentation.
