"""Deprecated compatibility import; use mechscape.api.routers.samples."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.samples is deprecated; use mechscape.api.routers.samples", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.api.routers.samples")
