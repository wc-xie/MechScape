# Quick Reference Guide - BioAFM Image Merger Module

## Installation
```bash
# No installation needed - module is in the same directory
# Just ensure dependencies are installed:
pip install numpy pillow matplotlib scipy
```

## Basic Usage (One-Liner)
```python
from bioafm_image_merger import process_tiling_folder

merger = process_tiling_folder("path/to/tiling/folder", 
                                visualize=True, 
                                generate_downsample=True, 
                                downsample_factor=10)
```

## For Other Scripts - Load Saved Data
```python
from bioafm_image_merger import load_metadata
import numpy as np
from PIL import Image

# Load downsampled image and metadata
img = np.array(Image.open("merged_downsample_10x.jpg"))
meta = load_metadata("merged_downsample_10x.json")

# Convert AFM position (mm) to image pixel
px = int((afm_x_mm - meta['canvas_bounds_mm']['min_x']) / meta['mm_per_pixel'])
py = int((afm_y_mm - meta['canvas_bounds_mm']['min_y']) / meta['mm_per_pixel'])
```

## AFM Integration Helper
```python
from example_afm_integration import AFMImageIntegrator

# Initialize
integrator = AFMImageIntegrator("image.jpg", "image.json")

# Convert coordinates
pixel_x, pixel_y = integrator.physical_to_pixel(x_mm, y_mm)
x_mm, y_mm = integrator.pixel_to_physical(pixel_x, pixel_y)

# Create overlay
integrator.overlay_measurements(
    positions_mm=afm_positions,  # Nx2 array of (x,y) in mm
    values=youngs_modulus,       # N array of values
    title="Young's Modulus",
    value_label="E (kPa)"
)
```

## Key Metadata Fields
```python
metadata['downsampling_factor']    # e.g., 10
metadata['mm_per_pixel']           # e.g., 0.01 mm/pixel
metadata['canvas_bounds_mm']       # {'min_x': ..., 'max_x': ..., 'min_y': ..., 'max_y': ...}
metadata['image_size_pixels']      # {'width': ..., 'height': ...}
```

## Output Files
```
folder_name_merged.jpg                    # Full resolution
folder_name_merged_downsample_10x.jpg     # Downsampled
folder_name_merged_downsample_10x.json    # Metadata (use this!)
folder_name_merged_downsample_10x.pkl     # Full Python object
```

## Coordinate Conversion Formula
```python
# Physical (mm) to Pixel
pixel_x = (x_mm - min_x) / mm_per_pixel
pixel_y = (y_mm - min_y) / mm_per_pixel

# Pixel to Physical (mm)
x_mm = min_x + pixel_x * mm_per_pixel
y_mm = min_y + pixel_y * mm_per_pixel
```

## Example: Overlay AFM on Tissue
```python
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from bioafm_image_merger import load_metadata

# Load
img = np.array(Image.open("tissue_10x.jpg"))
meta = load_metadata("tissue_10x.json")

# Your AFM data (positions in mm)
afm_x_mm = [5.0, 6.5, 4.2, ...]
afm_y_mm = [3.0, 4.5, 2.8, ...]
afm_values = [7.5, 8.2, 6.1, ...]  # e.g., Young's modulus

# Convert to pixels
def mm_to_px(x_mm, y_mm):
    px = int((x_mm - meta['canvas_bounds_mm']['min_x']) / meta['mm_per_pixel'])
    py = int((y_mm - meta['canvas_bounds_mm']['min_y']) / meta['mm_per_pixel'])
    return px, py

px_coords = [mm_to_px(x, y) for x, y in zip(afm_x_mm, afm_y_mm)]

# Plot
plt.figure(figsize=(15, 12))
plt.imshow(img)
plt.scatter([p[0] for p in px_coords], 
           [p[1] for p in px_coords],
           c=afm_values, s=100, cmap='viridis', 
           edgecolors='white', linewidths=2)
plt.colorbar(label='Young\'s Modulus (kPa)')
plt.title('AFM Measurements on Tissue')
plt.axis('off')
plt.show()
```

## Common Use Cases

### 1. Process new tiling data
```python
from bioafm_image_merger import process_tiling_folder
merger = process_tiling_folder("my_tiling_folder")
```

### 2. Load existing downsampled image
```python
from bioafm_image_merger import load_metadata
from PIL import Image
img = Image.open("downsample_10x.jpg")
meta = load_metadata("downsample_10x.json")
```

### 3. Check if AFM point is in bounds
```python
def is_in_bounds(x_mm, y_mm, meta):
    bounds = meta['canvas_bounds_mm']
    return (bounds['min_x'] <= x_mm <= bounds['max_x'] and
            bounds['min_y'] <= y_mm <= bounds['max_y'])
```

### 4. Get image resolution info
```python
print(f"Resolution: {meta['mm_per_pixel']:.4f} mm/pixel")
print(f"Image size: {meta['image_size_pixels']['width']} x {meta['image_size_pixels']['height']} pixels")
print(f"Physical size: {meta['canvas_bounds_mm']['max_x'] - meta['canvas_bounds_mm']['min_x']:.2f} x "
      f"{meta['canvas_bounds_mm']['max_y'] - meta['canvas_bounds_mm']['min_y']:.2f} mm")
```

## Files to Use in Other Scripts
- **Image**: `*_downsample_10x.jpg` (smaller, faster to load)
- **Metadata**: `*_downsample_10x.json` (coordinate info)
- **Helper**: `example_afm_integration.py` (copy AFMImageIntegrator class)

## Troubleshooting
- **Import error**: Make sure you're in the correct directory
- **Coordinate mismatch**: Check if AFM and tissue use same origin
- **Out of bounds**: Filter AFM points using `is_in_bounds()` first
- **Wrong coordinates**: Verify units (mm vs m) and coordinate system

## See Also
- `MODULE_RECONSTRUCTION_SUMMARY.md` - Complete overview
- `bioafm_image_merger/README.md` - Full API documentation
- `example_afm_integration.py` - Complete integration example
