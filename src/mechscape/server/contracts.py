"""Deprecated compatibility import; use mechscape.models.project."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.contracts is deprecated; use mechscape.models.project", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.models.project")
