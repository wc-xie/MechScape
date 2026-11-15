"""Deprecated compatibility import; use mechscape.application.imports.inspection."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.import_wizard is deprecated; use mechscape.application.imports.inspection", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.imports.inspection")
