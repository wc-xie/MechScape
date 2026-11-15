"""Deprecated compatibility import; use mechscape.science.registration.landmark."""
import importlib
import sys
import warnings
warnings.warn("mechscape.align.landmark is deprecated; use mechscape.science.registration.landmark", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.registration.landmark")
