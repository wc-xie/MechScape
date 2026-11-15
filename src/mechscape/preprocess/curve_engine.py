"""Deprecated compatibility import; use mechscape.science.curves.engine."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.curve_engine is deprecated; use mechscape.science.curves.engine", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.curves.engine")
