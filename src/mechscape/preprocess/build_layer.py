"""Deprecated compatibility import; use mechscape.application.processing.build_layer."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.build_layer is deprecated; use mechscape.application.processing.build_layer", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.build_layer")
