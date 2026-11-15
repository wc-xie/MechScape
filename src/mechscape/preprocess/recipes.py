"""Deprecated compatibility import; use mechscape.models.recipes."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.recipes is deprecated; use mechscape.models.recipes", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.models.recipes")
