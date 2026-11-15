"""Deprecated compatibility import; use mechscape.models.channels."""
import importlib
import sys
import warnings
warnings.warn("mechscape.core.model is deprecated; use mechscape.models.channels", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.models.channels")
