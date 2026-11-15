"""Deprecated compatibility import; use mechscape.application.legacy_state."""
import importlib
import sys
import warnings
warnings.warn("mechscape.server.state is deprecated; use mechscape.application.legacy_state", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.legacy_state")
