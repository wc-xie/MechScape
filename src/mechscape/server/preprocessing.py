"""Deprecated compatibility import; use mechscape.api.routers.preprocessing."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.preprocessing is deprecated; use mechscape.api.routers.preprocessing", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.api.routers.preprocessing")
