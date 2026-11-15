"""Deprecated compatibility import; use mechscape.science.registration.contour."""
import importlib
import sys
import warnings
warnings.warn("mechscape.align.contour is deprecated; use mechscape.science.registration.contour", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.registration.contour")
