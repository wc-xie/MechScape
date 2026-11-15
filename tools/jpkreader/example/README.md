# jpkreader Examples

This directory contains Jupyter notebook examples demonstrating the **enhanced jpkreader library** with **dynamic metadata extraction**. The new system automatically adapts to different JPK file formats without predefined structures, providing unified access to all metadata parameters.

## ✨ Dynamic Metadata Features

- **Universal Format Support**: Automatic adaptation to jpk-qi-data, jpk-qi-image, and jpk-force formats
- **YAML-like Structure**: Hierarchical organization with 9+ nesting levels
- **Common Parameter Access**: Consistent interface across all file types
- **Automatic Type Conversion**: String → numeric conversion where appropriate
- **No Hardcoded Limits**: Discovers new parameters automatically
- **Export Capabilities**: JSON/YAML export of complete or filtered metadata

## Notebooks Overview

### 1. `dynamic_metadata_showcase.ipynb` - ✨ **NEW: Dynamic Extraction Demo**
**Complete showcase of the new dynamic metadata extraction system**

- **Multi-Format Loading**: Load jpk-qi-data, jpk-qi-image, and jpk-force with same logic
- **Dynamic Structure Analysis**: Explore 9-level hierarchical metadata automatically discovered
- **Common Parameter Interface**: Universal access patterns across all JPK formats
- **Advanced Access Patterns**: Safe navigation, parameter search, and deep path access
- **Export Functionality**: JSON export of complete dynamic metadata structures
- **Cross-Format Comparison**: Side-by-side analysis of format differences
- **Type Conversion Demo**: Automatic string → numeric conversion examples

### 2. `jpk_file_examples.ipynb` - Comprehensive Overview
**Main tutorial covering all JPK file formats** *(Updated for dynamic extraction)*

- **Setup and Import Libraries**: Environment configuration and jpkreader import
- **JPK-QI-Image Files**: Load quantitative imaging files with multiple channels
- **JPK-QI-Data Files**: Access quantitative imaging data with force curves  
- **JPK-Force Files**: Load single force spectroscopy measurements
- **Metadata Extraction**: Display file properties and measurement parameters
- **Force Curve Visualization**: Extract and plot approach/retract curves
- **Data Analysis**: Statistical analysis and channel correlation
- **Data Export**: Save processed data in multiple formats (NumPy, CSV, HDF5)

### 3. `jpk_qi_image_detailed.ipynb` - QI Image Specialization
**Focused analysis of JPK-QI-Image files** *(Compatible with dynamic extraction)*

- **Multi-file Loading**: Load and compare multiple QI image files
- **Advanced Processing**: Height channel flattening, roughness analysis
- **Adhesion Analysis**: Binding event detection and statistics
- **Image Enhancement**: Advanced visualization techniques
- **Batch Processing**: Automated analysis workflows

### 4. `jpk_qi_data_analysis.ipynb` - QI Data Force Volume
**Comprehensive JPK-QI-Data analysis** *(Enhanced with dynamic metadata)*

- **Force Volume Inspection**: Understanding QI data structure
- **Image Map Visualization**: Display height, adhesion, and modulus maps
- **Force Curve Analysis**: Extract individual curves from the volume
- **Mechanical Property Maps**: Calculate elastic modulus distributions
- **Correlation Analysis**: Relate topography to mechanical properties

## Quick Start

1. **Install Requirements**:
   ```python
   # Required libraries
   import numpy as np
   import matplotlib.pyplot as plt
   import pandas as pd  # for data analysis
   ```

2. **Setup jpkreader Path**:
   ```python
   import sys, os
   sys.path.insert(0, os.path.join('..', '..'))  # Adjust path as needed
   from jpkreader import loadfile
   ```

3. **Load Any JPK File with Dynamic Metadata**:
   ```python
   # Universal loading function
   uff_data = loadfile('path/to/your/file.jpk-qi-image')
   
   # Access via common parameters (works across all formats)
   common = uff_data.filemetadata['common']
   print(f"Instrument: {common['instrument_name']}")
   print(f"Scan size: {common['scan_size']}")
   print(f"Software: {common['software_version']}")
   
   # Access format-specific content dynamically
   content = uff_data.filemetadata['content']
   print(f"Dynamic content keys: {list(content.keys())}")
   
   # Direct hierarchical access (auto-discovered)
   if 'quantitative-imaging-map' in content:
       qim = content['quantitative-imaging-map']
       print(f"Grid size: {qim['position-pattern']['grid']['ilength']}")
   ```

## Supported File Formats

The enhanced jpkreader supports:

| Format | Extension | Description | Example Use |
|--------|-----------|-------------|-------------|
| **JPK-QI-Image** | `.jpk-qi-image` | Quantitative imaging pictures | Topography, adhesion maps |
| **JPK-QI-Data** | `.jpk-qi-data` | Force volume data | Mechanical property mapping |
| **JPK-Force** | `.jpk-force` | Single force curves | Individual measurements |
| **JPK-Force-Map** | `.jpk-force-map` | Force mapping | Grid-based measurements |

## Dynamic Data Structure

All JPK files are loaded into a Universal File Format (UFF) object with **dynamic metadata extraction**:

```
UFF Object:
├── filemetadata/              # Dynamic metadata structure
│   ├── file/                  # File information
│   │   ├── path
│   │   ├── name  
│   │   ├── type               # jpk-qi-data, jpk-qi-image, jpk-force
│   │   └── size_bytes
│   ├── common/                # ✨ Common parameters across all formats
│   │   ├── instrument_name    # e.g., "JPK02673-H-24-00-0046"
│   │   ├── software_version   # e.g., "8.1.53"
│   │   ├── scan_size/         # Physical dimensions
│   │   ├── grid_pixels/       # Pixel resolution
│   │   ├── force_settings/    # Force curve parameters
│   │   └── curve_range/       # Force curve indices
│   ├── content/               # ✨ Dynamic format-specific content
│   │   ├── quantitative-imaging-map/  # (jpk-qi-data)
│   │   │   ├── description/
│   │   │   ├── position-pattern/
│   │   │   └── settings/      # 9-level nesting depth
│   │   ├── force-scan-series/ # (jpk-force)
│   │   │   ├── description/
│   │   │   └── force-segments/
│   │   └── [format-specific]  # Auto-discovered structures
│   └── experiment/            # Experiment metadata
│       ├── force_volume       # Boolean flag
│       ├── total_curves       # Number of force curves
│       └── file_type          # Format identifier
├── filemetadata/              # File properties and metadata
│   ├── file_type             # File format identifier
│   ├── file_path             # Original file location
│   ├── force_volume          # Boolean: contains force curves
│   ├── pixel_to_nm_scaling   # Image scaling factor
│   ├── curve_properties      # Force curve metadata
│   └── [format-specific]     # Additional metadata
│
└── imagedata/                # Image channel data
    ├── height_trace          # Topography channel (nm)
    ├── vDeflection_trace     # Deflection channel (V)  
    ├── adhesion_trace        # Adhesion channel (N)
    └── [other_channels]      # Additional channels
```

## Example Data

The notebooks are designed to work with JPK files in the `../../example_data/` directory. Update file paths in the notebooks to point to your data files.

Example file patterns:
- `*.jpk-qi-image` - Quantitative imaging files
- `*.jpk-qi-data` - QI data with force curves
- `*.jpk-force` - Single force measurements

## Common Workflows

### 1. Basic File Loading and Visualization
```python
# Load file
data = loadfile('file.jpk-qi-image')

# Quick visualization
import matplotlib.pyplot as plt
plt.imshow(data.imagedata['height_trace'])
plt.colorbar()
plt.title('Height Channel')
plt.show()
```

### 2. Multi-Channel Analysis
```python
# Compare channels
channels = ['height_trace', 'adhesion_trace']
fig, axes = plt.subplots(1, 2, figsize=(12, 5))

for i, channel in enumerate(channels):
    axes[i].imshow(data.imagedata[channel])
    axes[i].set_title(channel)
```

### 3. Data Export
```python
# Export to NumPy
np.save('height_data.npy', data.imagedata['height_trace'])

# Export to CSV
import pandas as pd
height_flat = data.imagedata['height_trace'].flatten()
df = pd.DataFrame({'height': height_flat})
df.to_csv('height_data.csv', index=False)
```

## Troubleshooting

### Common Issues

1. **File Not Found**: Update file paths in notebooks to match your data location
2. **Import Errors**: Ensure jpkreader path is correctly set
3. **Missing Channels**: Check available channels with `list(uff_data.imagedata.keys())`
4. **Memory Issues**: Large QI data files may require increased memory allocation

### Getting Help

1. Check the main notebook `jpk_file_examples.ipynb` for comprehensive examples
2. Verify file format support in `jpkreader.constants.jpkfiles`
3. Inspect file metadata: `print(uff_data.filemetadata)`

## Advanced Usage

For more advanced analysis:
- Implement custom processing functions
- Use the UFF structure for batch processing
- Combine multiple files for statistical analysis
- Export data for use in specialized AFM analysis software

## ✨ Dynamic Extraction Features (NEW)

### Quick Start with Dynamic Metadata
```python
# Load any JPK file with automatic dynamic extraction
data = loadfile('file.jpk-qi-data')

# Access common parameters (works across ALL JPK formats)
common = data.filemetadata['common']
print(f"Instrument: {common['instrument_name']}")
print(f"Scan size: {common['scan_size']['x_nm']} nm")
print(f"Grid: {common['grid_pixels']['x']}×{common['grid_pixels']['y']}")

# Access format-specific content dynamically discovered
content = data.filemetadata['content']
print(f"Dynamic content: {list(content.keys())}")

# Deep hierarchical access (9+ levels)
if 'quantitative-imaging-map' in content:
    qim = content['quantitative-imaging-map']
    extend_duration = qim['settings']['force-settings']['extend']['duration']
    setpoint = qim['settings']['force-settings']['extend']['setpoint']
    print(f"Approach: {extend_duration}s @ {setpoint} nN")
```

### Export Complete Metadata
```python
# Export all dynamic metadata to JSON
import json
with open('complete_metadata.json', 'w') as f:
    json.dump(data.filemetadata, f, indent=2, default=str)

# Export only common parameters
with open('common_params.json', 'w') as f:
    json.dump(data.filemetadata['common'], f, indent=2, default=str)
```

### Key Benefits
- **🔄 Universal**: Same extraction logic for jpk-qi-data, jpk-qi-image, jpk-force
- **📊 Complete**: Discovers 320+ parameters across 9 nesting levels
- **🏗️ Organized**: YAML-like hierarchical structure  
- **🔍 Consistent**: Common interface across all formats
- **⚡ Smart**: Auto string→numeric type conversion
- **💾 Export Ready**: JSON/YAML output for analysis
- **🚀 Future Proof**: Adapts to new JPK formats automatically

**Start with `dynamic_metadata_showcase.ipynb` to see these features in action!**

## Contributing

To add new examples or improve existing ones:
1. Follow the existing notebook structure
2. Include comprehensive comments and documentation  
3. Test with multiple file types
4. Update this README with new features
5. Showcase dynamic metadata extraction capabilities