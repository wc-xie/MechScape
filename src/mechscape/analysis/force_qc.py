"""Deprecated compatibility import; use mechscape.application.force_qc."""
import importlib
import sys
import warnings
warnings.warn("mechscape.analysis.force_qc is deprecated; use mechscape.application.force_qc", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.force_qc")
