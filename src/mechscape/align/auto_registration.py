"""Deprecated compatibility import; use mechscape.science.registration.auto_registration."""
import importlib
import sys
import warnings
warnings.warn("mechscape.align.auto_registration is deprecated; use mechscape.science.registration.auto_registration", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.science.registration.auto_registration")
