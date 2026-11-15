"""Deprecated compatibility import; use mechscape.application.imports.multimodal."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.multimodal_import is deprecated; use mechscape.application.imports.multimodal", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.imports.multimodal")
