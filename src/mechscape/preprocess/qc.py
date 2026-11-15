"""Deprecated compatibility import; use mechscape.application.processing.qc."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.qc is deprecated; use mechscape.application.processing.qc", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.qc")
