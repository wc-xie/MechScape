# File containing the following functions:
# - parseJPKheader: Used to load the metadata from a JPK file.
# - parseJPKsegmentheader: Used to load the metadata of each segment
#   for each force curve in a JPK file.
# Uses dynamic YAML-like structure based on actual file content.

import os
import re
from typing import Dict, Any, Union

from ..constants import *
from ..dynamic_metadata import create_dynamic_metadata


def parseJPKheader(filepath, header_properties, shared_data_properties, filesuffix):
    """
    Parse JPK file header into dynamic YAML-like metadata structure.
    
    Args:
        filepath (str): Path to the JPK file
        header_properties (dict): Dictionary containing metadata from header.properties
        shared_data_properties (dict): Dictionary containing metadata from shared-data/header.properties
        filesuffix (str): File extension suffix
    
    Returns:
        dict: Dynamic hierarchical metadata structure built from actual file content:
        
        file:
          path: "/path/to/file"
          name: "filename.ext"
          type: "jpk-qi-data"
          size_bytes: 123456
        
        content:
          quantitative-imaging-map:
            description:
              instrument: "JPK02673-H-24-00-0046"
              source-software: "8.1.53"
            position-pattern:
              grid:
                ilength: 256
                jlength: 256
                ulength: 0.0001
                vlength: 0.0001
            settings:
              force-settings:
                extend:
                  duration: 0.075
                  num-points: 3000
        
        common: (Computed common parameters for easy access)
          instrument_name: "JPK02673-H-24-00-0046"
          grid_pixels: {x: 256, y: 256}
          scan_size: {x: 0.0001, y: 0.0001, x_nm: 100000, y_nm: 100000}
    """
    
    # Create dynamic metadata from header properties
    metadata, accessor = create_dynamic_metadata(header_properties, filepath)
    
    # Add shared data properties if available
    if shared_data_properties:
        shared_metadata, shared_accessor = create_dynamic_metadata(shared_data_properties)
        metadata['shared_data'] = shared_metadata['content']
    
    # Add computed common parameters for easy access
    metadata['common'] = accessor.to_simple_dict()
    
    # Add file type specific info
    metadata['file']['type'] = filesuffix
    
    # Add experiment specific information
    curve_range = accessor.get_curve_range()
    metadata['experiment'] = {
        'force_volume': filesuffix in ("jpk-force-map", "jpk-qi-data"),
        'total_curves': curve_range['total'] or 0,
        'file_type': filesuffix
    }
    
    # Determine height channel from available channels in shared data
    if shared_data_properties:
        height_channels = ['measuredHeight', 'capacitiveSensorHeight', 'height', 'cellhesion-height']
        height_channel_key = None
        
        # Look for channel information in shared data
        for channel in height_channels:
            if channel in str(shared_data_properties):
                height_channel_key = channel
                break
        
        metadata['experiment']['height_channel_key'] = height_channel_key
    
    return metadata


def parseJPKsegmentheader(curve_properties, curve_index, file_type, segment_header, shared_data_properties, segment_id):
    """
    Parse JPK segment header into dynamic YAML-like structure.
    
    Args:
        curve_properties (dict): Dictionary containing all the metadata for each force curve
        curve_index (str): Index of the current curve
        file_type (str): JPK file extension type
        segment_header (dict): Dictionary containing metadata from segment-header
        shared_data_properties (dict): Dictionary containing metadata from shared-data/header.properties  
        segment_id (str): Position of the segment in the force curve
    
    Returns:
        dict: Updated curve_properties with new segment in dynamic hierarchical format
    """
    
    # Create dynamic metadata from segment properties
    segment_metadata, segment_accessor = create_dynamic_metadata(segment_header)
    
    # Initialize curve if not exists
    if str(curve_index) not in curve_properties:
        curve_properties[str(curve_index)] = {}
    
    # Store dynamic metadata structure
    curve_properties[str(curve_index)][segment_id] = {
        'content': segment_metadata['content'],
        'common': segment_accessor.to_simple_dict()
    }
    
    return curve_properties