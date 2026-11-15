"""Deprecated compatibility import; use mechscape.science.spatial."""
import importlib
import sys
import warnings
warnings.warn("mechscape.core.spatial is deprecated; use mechscape.science.spatial", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.spatial")
