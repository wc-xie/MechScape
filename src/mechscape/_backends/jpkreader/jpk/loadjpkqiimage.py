"""Module for loading JPK .jpk-qi-image files into the UFF format."""

import os
import numpy as np
import tifffile
from pathlib import Path

def loadJPKQIImage(filepath, UFF):
    """
    Load JPK .jpk-qi-image files.
    
    This function loads JPK quantum imaging (qi-image) files directly as TIFF files
    and extracts image data with proper scaling. It's based on the JPKQIIMAGEReader
    but adapted for the mechscape._backends.jpkreader UFF structure.
    
    Parameters:
        filepath (str): Path to the .jpk-qi-image file.
        UFF (uff.UFF): UFF object to load the metadata and image data into.
    
    Returns:
        UFF (uff.UFF): UFF object containing the loaded metadata and image data.
    """
    # JPK QI Image tags configuration (based on JPKQIIMAGEReader default_config.yaml)
    jpk_tags = {
        "n_slots": 32896,
        "default_slot": 32897,
        "first_slot_tag": 32912,
        "first_scaling_type": 32931,
        "first_scaling_name": 32932,
        "first_offset_name": 32933,
        "channel_name": 32848,
        "trace_retrace": 32849,
        "grid_ulength": 32834,
        "grid_vlength": 32835,
        "grid_ilength": 32838,
        "grid_jlength": 32839,
        "slot_size": 48
    }
    
    # Set basic file metadata
    # Create structured metadata for JPK-QI-Image files
    UFF.filemetadata = {
        'file': {
            'path': filepath,
            'name': os.path.basename(filepath),
            'type': 'jpk-qi-image',
            'size_bytes': os.path.getsize(filepath)
        },
        'experiment': {
            'force_volume': False,  # QI images are not force volumes
            'total_curves': 0  # No curves in image files
        }
    }
    UFF.isFV = False
    
    # Load the TIFF file
    with tifffile.TiffFile(filepath) as tif:
        # Get pixel to nm scaling from metadata
        metadata_page = tif.pages[0] if len(tif.pages) > 0 else None
        if metadata_page:
            pixel_to_nm = _jpk_pixel_to_nm_scaling(metadata_page, jpk_tags)
        else:
            pixel_to_nm = 1.0
            
        # Get channel list and load images
        imagedata = {}
        channel_list = {}
        
        # Skip first page (thumbnail) and process actual image data
        for i, page in enumerate(tif.pages[1:] if len(tif.pages) > 1 else tif.pages):
            try:
                # Get channel name
                if jpk_tags["channel_name"] in page.tags:
                    channel_name = page.tags[jpk_tags["channel_name"]].value
                else:
                    channel_name = f"Channel_{i}"
                    
                # Determine if trace or retrace
                if jpk_tags["trace_retrace"] in page.tags:
                    tr_rt = "trace" if page.tags[jpk_tags["trace_retrace"]].value == 0 else "retrace"
                else:
                    tr_rt = "trace"
                    
                # Create channel identifier
                channel_id = f"{channel_name}_{tr_rt}"
                channel_list[channel_id] = i + 1
                
                # Load and scale the image
                image = page.asarray()
                scaling, offset = _get_z_scaling(tif, i + 1, jpk_tags, page)
                scaled_image = (image * scaling) + offset
                
                # Apply unit conversion for height channels
                if channel_name.lower() in ("height", "measuredheight", "amplitude"):
                    scaled_image = scaled_image * 1e9  # Convert to nanometers
                    
                # Flip image vertically (standard for AFM images)
                scaled_image = np.flipud(scaled_image)
                
                imagedata[channel_id] = scaled_image
                
            except Exception as e:
                print(f"Warning: Could not process page {i}: {str(e)}")
                continue
                
        # Store image data and metadata
        UFF.imagedata = imagedata
        UFF.filemetadata['channel_list'] = channel_list
        UFF.filemetadata['pixel_to_nm_scaling'] = pixel_to_nm
        UFF.filemetadata['available_channels'] = list(channel_list.keys())
        
        # Add image dimensions if available
        if imagedata:
            sample_image = next(iter(imagedata.values()))
            UFF.filemetadata['image_height'] = sample_image.shape[0]
            UFF.filemetadata['image_width'] = sample_image.shape[1]
        
    return UFF


def _jpk_pixel_to_nm_scaling(tiff_page, jpk_tags):
    """
    Extract pixel to nm scaling from the JPK image metadata.
    
    Parameters:
        tiff_page: TiffFile page containing metadata
        jpk_tags (dict): Dictionary of JPK tags
        
    Returns:
        float: Pixel to nanometer scaling factor
    """
    try:
        length = tiff_page.tags[jpk_tags["grid_ulength"]].value
        width = tiff_page.tags[jpk_tags["grid_vlength"]].value
        length_px = tiff_page.tags[jpk_tags["grid_ilength"]].value
        width_px = tiff_page.tags[jpk_tags["grid_jlength"]].value
        
        px_to_nm = (length / length_px, width / width_px)[0]
        return px_to_nm * 1e9
    except KeyError:
        # If scaling tags are not found, return default scaling
        return 1.0


def _get_number_of_slots(tif, channel_idx, jpk_tags):
    """
    Retrieve the number of slots from a JPK image channel.
    
    Parameters:
        tif: TiffFile object
        channel_idx (int): Channel index
        jpk_tags (dict): Dictionary of JPK tags
        
    Returns:
        int: Number of slots
    """
    try:
        if channel_idx < len(tif.pages) and jpk_tags["n_slots"] in tif.pages[channel_idx].tags:
            return int(tif.pages[channel_idx].tags[jpk_tags["n_slots"]].value)
        return 0
    except (ValueError, KeyError, IndexError):
        return 0


def _get_z_scaling(tif, channel_idx, jpk_tags, page=None):
    """
    Extract the z scaling factor and offset for a JPK image channel.
    
    Parameters:
        tif: TiffFile object  
        channel_idx (int): Channel index
        jpk_tags (dict): Dictionary of JPK tags
        page: TiffFile page (optional, will use channel_idx to get page if not provided)
        
    Returns:
        tuple[float, float]: (scaling, offset)
    """
    try:
        if page is None:
            if channel_idx >= len(tif.pages):
                return 1.0, 0.0
            page = tif.pages[channel_idx]
            
        n_slots = _get_number_of_slots(tif, channel_idx, jpk_tags)
        if n_slots == 0:
            return 1.0, 0.0
            
        # Find default slot
        default_slot_tag = jpk_tags.get("default_slot")
        if default_slot_tag not in page.tags:
            return 1.0, 0.0
            
        default_slot_value = page.tags[default_slot_tag].value
        
        # Find which slot is the default
        default_slot_num = None
        for slot in range(n_slots):
            slot_start = jpk_tags["first_slot_tag"] + (slot * jpk_tags["slot_size"])
            slot_end = slot_start + jpk_tags["slot_size"]
            
            for tag_id in range(slot_start, slot_end):
                if str(tag_id) in page.tags:
                    if page.tags[str(tag_id)].value == default_slot_value:
                        default_slot_num = slot
                        break
            if default_slot_num is not None:
                break
                
        if default_slot_num is None:
            return 1.0, 0.0
            
        # Get scaling type for default slot
        scaling_type_tag = jpk_tags["first_scaling_type"] + (jpk_tags["slot_size"] * default_slot_num)
        if str(scaling_type_tag) not in page.tags:
            return 1.0, 0.0
            
        scaling_type = page.tags[str(scaling_type_tag)].value
        
        if scaling_type == "LinearScaling":
            scaling_name_tag = jpk_tags["first_scaling_name"] + (jpk_tags["slot_size"] * default_slot_num)
            offset_name_tag = jpk_tags["first_offset_name"] + (jpk_tags["slot_size"] * default_slot_num)
            
            if str(scaling_name_tag) in page.tags and str(offset_name_tag) in page.tags:
                scaling = float(page.tags[str(scaling_name_tag)].value)
                offset = float(page.tags[str(offset_name_tag)].value)
                return scaling, offset
                
        elif scaling_type == "NullScaling":
            return 1.0, 0.0
            
        return 1.0, 0.0
        
    except Exception:
        # If anything goes wrong, return safe defaults
        return 1.0, 0.0