"""Deprecated compatibility import; use mechscape.api.routers.force_qc."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.force_qc is deprecated; use mechscape.api.routers.force_qc", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.api.routers.force_qc")
