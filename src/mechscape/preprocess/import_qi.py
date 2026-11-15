"""Deprecated compatibility import; use mechscape.application.processing.import_qi."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.import_qi is deprecated; use mechscape.application.processing.import_qi", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.import_qi")
