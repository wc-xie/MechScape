"""Deprecated compatibility import; use mechscape.science.curves.pause_models."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.pause_models is deprecated; use mechscape.science.curves.pause_models", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.curves.pause_models")
