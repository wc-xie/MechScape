# JPK File Format Analysis - jpkreader/jpk/

## Overview

This document provides a comprehensive analysis of JPK file formats handled by the jpkreader, specifically focusing on **jpk-qi-data** and **jpk-qi-image** formats. The analysis is based on the dynamic metadata extraction system implemented in the codebase.

---

## File Format Summary

| Format | Full Name | Purpose | Internal Structure | Size Range |
|--------|-----------|---------|-------------------|------------|
| **jpk-qi-data** | JPK Quantitative Imaging Data | Force Volume Mapping | ZIP Archive | 15+ MB |
| **jpk-qi-image** | JPK Quantitative Imaging Image | TIFF-based Images | TIFF with JPK Tags | 1-2 MB |

---

## JPK-QI-Data (.jpk-qi-data)

### Purpose
Force Volume (FV) data files containing spatially-resolved force curves arranged in a grid pattern. Each pixel contains complete force-distance curves with approach and retract segments.

### File Structure Tree
```
📦 c-d3-kj-2-qi-data-2025.10.21-14.15.41.946.jpk-qi-data (ZIP Archive)
├── 📄 header.properties                    # Global file metadata
├── 📂 shared-data/
│   └── 📄 header.properties               # Shared experiment settings
├── 📂 index/
│   ├── 📂 0/
│   │   ├── 📂 segments/
│   │   │   ├── 📂 0/                      # Approach segment
│   │   │   │   ├── 📄 segment-header.properties
│   │   │   │   └── 📂 channels/
│   │   │   │       ├── 📄 height.dat
│   │   │   │       ├── 📄 vDeflection.dat
│   │   │   │       └── 📄 measuredHeight.dat
│   │   │   └── 📂 1/                      # Retract segment
│   │   │       ├── 📄 segment-header.properties
│   │   │       └── 📂 channels/
│   │   │           ├── 📄 height.dat
│   │   │           ├── 📄 vDeflection.dat
│   │   │           └── 📄 measuredHeight.dat
│   ├── 📂 1/ ... 📂 255/                  # Force curves for each pixel
└── 📂 quantitative-imaging-map/
    ├── 📄 header.properties               # QI-specific metadata
    └── 📂 data/                           # Grid position data
```

### Metadata Hierarchy (9 levels deep, 320+ parameters)
```yaml
content:
  jpk-data-file: "JPK-qi"
  file-format-version: 3
  quantitative-imaging-map:
    description:
      instrument: "JPK02673-H-24-00-0046"
      software-version: "8.1.53"
      date: "2025-10-21 14:15:41.946 +0800"
    position-pattern:
      grid:
        ilength: 256          # X pixels
        jlength: 256          # Y pixels
        ulength: 100000.0     # X scan size (nm)
        vlength: 100000.0     # Y scan size (nm)
    settings:
      force-settings:
        extend:
          duration: 0.0667    # Approach time (s)
          num-points: 2000    # Data points per curve
          z-start: 2.0e-6     # Start height (m)
          z-end: 0.0          # End height (m)
          setpoint: 0.519     # Force setpoint (nN)
        retract:
          duration: 0.0667    # Retract time (s)
          num-points: 2000    # Data points per curve
          z-start: 2.0e-6     # Start height (m)
          z-end: 0.0          # End height (m)
          setpoint: 0.138     # Force setpoint (nN)
```

### Key Characteristics
- **Grid Resolution**: 256×256 pixels (65,536 total force curves)
- **Scan Area**: 100×100 μm (390.6 nm/pixel)
- **Force Curves**: 2×2000 points per pixel (approach + retract)
- **Total Data Points**: ~262 million measurements
- **Feedback Mode**: Contact mode AFM
- **File Size**: ~15 MB (compressed)

### Processing Pipeline
1. **loadJPKfile.py**: Main loader, identifies as Force Volume
2. **parseJPKheader.py**: Extracts global metadata using dynamic system
3. **loadjpkimg.py**: Loads image data and force curves per pixel
4. **Dynamic Extraction**: Creates 9-level nested YAML structure

---

## JPK-QI-Image (.jpk-qi-image)

### Purpose
TIFF-based image files containing processed AFM images derived from force volume data. These are visualization/analysis results rather than raw data.

### File Structure Tree
```
📦 c-d3-kj-2qi-fit-2025.10.21-14.15.41.946.jpk-qi-image (TIFF with JPK Tags)
├── 🖼️ TIFF Image Data                     # Processed image pixels
├── 🏷️ Standard TIFF Tags                  # Width, height, data type
└── 🏷️ JPK Custom Tags                     # JPK-specific metadata
    ├── Tag 32896: n_slots = 4            # Number of data channels
    ├── Tag 32897: default_slot = 0       # Primary channel index
    ├── Tag 32834: grid_ulength           # X scan size
    ├── Tag 32835: grid_vlength           # Y scan size
    ├── Tag 32838: grid_ilength           # X pixels
    ├── Tag 32839: grid_jlength           # Y pixels
    ├── Tag 32848: channel_name           # Channel identifier
    ├── Tag 32849: trace_retrace          # Scan direction
    └── Tag 32912+: slot_data            # Channel-specific data
```

### Metadata Structure (Simplified, TIFF-based)
```yaml
file:
  type: "jpk-qi-image"
  size_bytes: 1373392
  image_width: 256
  image_height: 256

available_channels:
  - "Height"
  - "Adhesion" 
  - "Young Modulus"
  - "Fit Quality"

pixel_to_nm_scaling:
  x: 390.625  # nm/pixel
  y: 390.625  # nm/pixel

experiment:
  force_volume: false
  total_curves: 0
  type: "processed_image"
```

### Key Characteristics
- **Image Type**: Processed TIFF (256×256 pixels)
- **Data Channels**: Multiple AFM parameters (height, adhesion, modulus)
- **File Size**: ~1.3 MB (much smaller than raw data)
- **Metadata Depth**: Shallow (TIFF tag-based)
- **Purpose**: Visualization and analysis results

### Processing Pipeline
1. **loadJPKQIImage.py**: TIFF-based loader using tifffile
2. **TIFF Tag Extraction**: Reads JPK custom tags (32896-32950 range)
3. **Channel Processing**: Extracts multiple image channels
4. **Scaling Application**: Converts pixels to physical units

---

## Implementation in jpkreader/jpk/

### Core Components

| File | Purpose | Formats Handled |
|------|---------|----------------|
| **loadjpkfile.py** | Main dispatcher and ZIP archive handler | jpk-qi-data, jpk-force |
| **loadjpkqiimage.py** | TIFF-based image loader with JPK tags | jpk-qi-image |
| **parsejpkheader.py** | Dynamic metadata extraction system | All JPK formats |
| **loadjpkimg.py** | Image data extraction from ZIP archives | jpk-qi-data |
| **loadjpkcurve.py** | Individual force curve processing | jpk-qi-data, jpk-force |

### Dynamic Metadata System

The dynamic extraction system (implemented in `parsejpkheader.py`) automatically adapts to different JPK formats:

```python
# Automatic format detection and processing
def parseJPKheader(filepath, header_properties, shared_data_props, filesuffix):
    # Dynamic extraction - no predefined structures needed
    dynamic_metadata = create_dynamic_metadata(header_properties)
    
    # Common parameter extraction (works across all formats)
    common_params = CommonParameterAccessor(dynamic_metadata)
    
    return unified_metadata_structure
```

### Format-Specific Adaptations

**JPK-QI-Data Processing:**
- ZIP archive extraction
- Grid-based force curve organization
- Multi-level metadata hierarchy (9 deep)
- Force volume flag detection

**JPK-QI-Image Processing:**
- Direct TIFF file reading
- JPK custom tag interpretation
- Channel-based image organization
- Pixel-to-nanometer scaling

---

## Usage Examples

### Loading JPK-QI-Data
```python
from jpkreader import loadfile

# Load force volume data
UFF = loadfile("data.jpk-qi-data")

# Access metadata
scan_size = UFF.filemetadata['common']['scan_size']
force_curves = UFF.filemetadata['common']['curve_range']['total']

# Access image data
height_image = UFF.imagedata['Height']['data']
```

### Loading JPK-QI-Image
```python
from jpkreader import loadfile

# Load processed image
UFF = loadfile("image.jpk-qi-image")

# Access image channels
channels = UFF.filemetadata['available_channels']
image_data = UFF.imagedata[channels[0]]['data']
```

---

## Technical Specifications

### File Size Comparison
| Format | Typical Size | Content | Compression |
|--------|-------------|---------|-------------|
| jpk-qi-data | 15-50 MB | Raw force curves (256² × 4000 points) | ZIP compressed |
| jpk-qi-image | 1-5 MB | Processed images (256² × N channels) | TIFF compressed |

### Data Density
- **jpk-qi-data**: ~262 million data points per file
- **jpk-qi-image**: ~65,536 pixels × N channels

### Metadata Complexity
- **jpk-qi-data**: 9-level hierarchy, 320+ parameters
- **jpk-qi-image**: 2-level structure, ~20 parameters

---

## Benefits of Dynamic Extraction

✅ **Universal Compatibility**: Same extraction logic works for all formats
✅ **Format Adaptability**: Automatically discovers format-specific parameters  
✅ **No Predefined Limitations**: Adapts to new JPK format versions
✅ **Consistent Access Patterns**: Common parameters available across formats
✅ **Hierarchical Organization**: Maintains logical parameter grouping
✅ **Type Conversion**: Automatic string→numeric conversion

This dynamic approach eliminates the need for format-specific hardcoded extraction patterns while maintaining full compatibility across the JPK ecosystem.