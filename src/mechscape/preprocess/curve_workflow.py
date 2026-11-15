"""Deprecated compatibility import; use mechscape.application.processing.curve_workflow."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.curve_workflow is deprecated; use mechscape.application.processing.curve_workflow", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.processing.curve_workflow")
