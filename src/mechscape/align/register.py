"""Deprecated compatibility import; use mechscape.application.registration."""
import importlib
import sys
import warnings
warnings.warn("mechscape.align.register is deprecated; use mechscape.application.registration", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.registration")
