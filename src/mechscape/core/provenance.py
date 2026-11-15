"""Deprecated compatibility import; use mechscape.models.provenance."""
import importlib
import sys
import warnings
warnings.warn("mechscape.core.provenance is deprecated; use mechscape.models.provenance", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.models.provenance")
