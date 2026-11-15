"""Deprecated compatibility import; use mechscape.application.interpolation."""
import importlib
import sys
import warnings
warnings.warn("mechscape.explore.interpolation is deprecated; use mechscape.application.interpolation", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.interpolation")
