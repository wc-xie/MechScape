#!/usr/bin/env python3
"""
BioAFM Image Merger Simple GUI Launcher

Run this script to launch the simple graphical user interface.

Usage:
    python run_simple_gui.py
"""

import sys
from pathlib import Path

# Add parent directory to path so we can import the package
parent_dir = Path(__file__).parent.parent
if str(parent_dir) not in sys.path:
    sys.path.insert(0, str(parent_dir))

from mechscape._backends.bioafm_image_merger.simple_gui import run_simple_gui

if __name__ == "__main__":
    run_simple_gui()