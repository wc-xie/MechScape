"""Deprecated compatibility import; use mechscape.models.config."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.config is deprecated; use mechscape.models.config", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.models.config")
