"""
BioAFM Image Merger Module

A Python package for processing BioAFM optical calibration data and merging 
tiling images to generate complete tissue images with proper spatial positioning.

Main Components:
    - OpticalCalibration: Data class for optical calibration information
    - TissueImageMerger: Main class for merging tiling images
    - ImageDownsampler: Utility for generating downsampled images with metadata
    - load_metadata: Load metadata from JSON file
    - load_downsampled_data: Load full downsampler from pickle

Author: Generated for Spatial Mechanical Mapping Research
Date: 2025-10-28
"""

from .calibration import OpticalCalibration
from .merger import TissueImageMerger
from .downsampler import ImageDownsampler, load_metadata, load_downsampled_data
from .utils import process_tiling_folder

__version__ = "1.0.0"
__all__ = [
    "OpticalCalibration",
    "TissueImageMerger", 
    "ImageDownsampler",
    "load_metadata",
    "load_downsampled_data",
    "process_tiling_folder"
]
