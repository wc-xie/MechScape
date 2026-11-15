"""Deprecated compatibility import; use mechscape.application.processing.import_scans."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.import_scans is deprecated; use mechscape.application.processing.import_scans", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.import_scans")
