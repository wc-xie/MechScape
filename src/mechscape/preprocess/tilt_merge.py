"""Deprecated compatibility import; use mechscape.application.processing.tilt_merge."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.tilt_merge is deprecated; use mechscape.application.processing.tilt_merge", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.tilt_merge")
