"""Deprecated compatibility import; use mechscape.api.app."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.app is deprecated; use mechscape.api.app", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.api.app")
