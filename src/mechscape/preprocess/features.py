"""Deprecated compatibility import; use mechscape.application.processing.features."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.features is deprecated; use mechscape.application.processing.features", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.features")
