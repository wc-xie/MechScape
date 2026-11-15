import os
from itertools import groupby
from zipfile import ZipFile
from .parsejpkheader import parseJPKheader, parseJPKsegmentheader
from .loadjpkimg import loadJPKimg
from .loadjpkqiimage import loadJPKQIImage

def loadJPKfile(filepath, UFF, filesuffix):
    """
    Function used to load the metadata of a JPK file.

            Parameters:
                    filepath (str): Path to the JPK file.
                    UFF (uff.UFF): UFF object to load the metadata into.
                    filesuffix (str): JPK file extension.
            
            Returns:
                    UFF (uff.UFF): UFF object containing the loaded metadata.
    """
    
    # Handle .jpk-qi-image files differently as they are direct TIFF files
    if filesuffix == 'jpk-qi-image':
        return loadJPKQIImage(filepath, UFF)
    
    with open(filepath, 'rb') as file:
        afm_file = ZipFile(file)
        # Get global metadata stored in the files: header.properties and shared-data/header.properties
        headercontents = afm_file.read('header.properties')
        header_properties_raw = bytes(headercontents).decode().splitlines()
        header_properties = {item.split("=")[0]:item.split("=")[1] for item in header_properties_raw if not item.startswith("#")}
        
        sharedheadercontents = afm_file.read('shared-data/header.properties')
        shared_data_properties_raw = bytes(sharedheadercontents).decode().splitlines()
        UFF._sharedataprops = {item.split("=")[0]:item.split("=")[1] for item in shared_data_properties_raw if not item.startswith("#")}

        UFF.filemetadata = parseJPKheader(filepath, header_properties, UFF._sharedataprops, filesuffix)
        UFF.isFV = bool(UFF.filemetadata.get("experiment", {}).get("force_volume", False))

        paths = [name for name in afm_file.namelist() if "segments" in name]

        if filesuffix in ("jpk-force-map", "jpk-qi-data"):
            # Function to group paths by index
            group_keyf = lambda text: int(text.split("/")[1])
            # Function to sort lists of paths by the index
            list_keyf = lambda list: int(list[0].split("/")[1])
            # Group all the paths of the same index
            grouped_paths = [list(items) for _, items in groupby(paths, key=group_keyf)]
            # Sort the path groups based on index
            grouped_paths = sorted(grouped_paths, key=list_keyf)
            # Load image data if scan
            UFF.imagedata = loadJPKimg(UFF)

        else:
            # If not a map, all paths correspond to the same curve.
            grouped_paths = [paths]
        
        UFF._groupedpaths = grouped_paths

        curve_properties = {}

        curve_indices = UFF.filemetadata["experiment"]["total_curves"] - 1

        index = 1 if curve_indices == 0 else 3

        # Safe key function that handles paths with different lengths
        def safe_keyf(text):
            parts = text.split("/")
            if index < len(parts):
                return parts[index]
            else:
                # For shorter paths, use a fallback or the last available part
                return parts[-1] if parts else ""
        
        keyf = safe_keyf
        groupded_paths = [list(items) for _, items in groupby(sorted(paths), key=keyf)][1:]

        for segment_group in groupded_paths:
            if index == 3:
                parts = segment_group[0].split("/")
                curve_id = parts[1] if len(parts) > 1 else '0'
            else:
                curve_id = '0'
            
            # Safe extraction of segment_id
            parts = segment_group[0].split("/")
            if index < len(parts):
                segment_id = parts[index]
            else:
                segment_id = parts[-1] if parts else "unknown"
                
            if not curve_id in curve_properties.keys():
                curve_properties.update({curve_id:{}})

            for path in segment_group:
                data_type = path.split("/")[-1].split(".")[0]

                if data_type == 'segment-header':
                    metadatacontents = afm_file.read(path)
                    metadata_raw = bytes(metadatacontents).decode().splitlines()
                    # segment_metadata = jprops.load_properties(metadata_raw)
                    segment_metadata = {item.split("=")[0]:item.split("=")[1] for item in metadata_raw if not item.startswith("#")}
                    curve_properties = parseJPKsegmentheader(curve_properties, curve_id, filesuffix, segment_metadata, UFF._sharedataprops, segment_id)
        
        # Extract channels from structured format
        try:
            if '0' in curve_properties and '0' in curve_properties['0']:
                segment_data = curve_properties['0']['0']
                if 'basic' in segment_data and 'channels' in segment_data['basic']:
                    channels = segment_data['basic']['channels']
                else:
                    channels = []
            else:
                channels = []
        except (KeyError, TypeError):
            channels = []

        # Deflection channels
        found_vDeflection = "vDeflection"  in channels

        # Prioritize data obtained from the height sensor.
        if "measuredHeight" in channels: height_channel_key = "measuredHeight"
        elif "capacitiveSensorHeight" in channels: height_channel_key = "capacitiveSensorHeight"
        elif "height" in channels: height_channel_key = "height"
        elif "cellhesion-height" in channels: height_channel_key = "cellhesion-height"
        else: height_channel_key = None

        UFF.filemetadata['found_vDeflection'] = found_vDeflection
        UFF.filemetadata['height_channel_key'] = height_channel_key

        UFF.filemetadata['curve_properties'] = curve_properties

    return UFF