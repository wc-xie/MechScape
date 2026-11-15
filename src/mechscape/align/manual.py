"""Deprecated compatibility import; use mechscape.science.registration.manual."""
import importlib
import sys
import warnings
warnings.warn("mechscape.align.manual is deprecated; use mechscape.science.registration.manual", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.registration.manual")
