"""Deprecated compatibility import; use mechscape.science.registration.tps."""
import importlib
import sys
import warnings
warnings.warn("mechscape.align.tps is deprecated; use mechscape.science.registration.tps", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.registration.tps")
