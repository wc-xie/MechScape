"""Deprecated compatibility import; use mechscape.science.curves.jpk_parity."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.jpk_parity is deprecated; use mechscape.science.curves.jpk_parity", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.curves.jpk_parity")
