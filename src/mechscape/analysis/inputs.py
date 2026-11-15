"""Deprecated compatibility import; use mechscape.application.analysis_inputs."""
import importlib
import sys
import warnings
warnings.warn("mechscape.analysis.inputs is deprecated; use mechscape.application.analysis_inputs", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.application.analysis_inputs")
