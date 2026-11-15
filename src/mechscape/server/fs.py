"""Deprecated compatibility import; use mechscape.api.filesystem."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.fs is deprecated; use mechscape.api.filesystem", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.api.filesystem")
