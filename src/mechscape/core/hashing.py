"""Deprecated compatibility import; use mechscape.io.hashing."""
import importlib
import sys
import warnings
warnings.warn("mechscape.core.hashing is deprecated; use mechscape.io.hashing", DeprecationWarning, stacklevel=2)
sys.modules[__name__] = importlib.import_module("mechscape.io.hashing")
