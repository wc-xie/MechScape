"""Deprecated compatibility import; use mechscape.api.routers.features."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.features is deprecated; use mechscape.api.routers.features", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.api.routers.features")
