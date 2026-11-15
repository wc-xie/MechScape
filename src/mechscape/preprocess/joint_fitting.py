"""Deprecated compatibility import; use mechscape.science.curves.joint_fitting."""
import importlib
import sys
import warnings
warnings.warn("mechscape.preprocess.joint_fitting is deprecated; use mechscape.science.curves.joint_fitting", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.curves.joint_fitting")
