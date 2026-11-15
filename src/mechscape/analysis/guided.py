"""Deprecated compatibility import; use mechscape.science.analysis.guided."""
import importlib
import sys
import warnings
warnings.warn("mechscape.analysis.guided is deprecated; use mechscape.science.analysis.guided", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.analysis.guided")
