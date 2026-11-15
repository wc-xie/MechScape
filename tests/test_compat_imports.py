"""Deprecated imports resolve to the same objects, not duplicate implementations."""

import importlib
import pytest


@pytest.mark.parametrize(
    "old,new",
    [
        ("mechscape.server.contracts", "mechscape.models.project"),
        ("mechscape.preprocess.recipes", "mechscape.models.recipes"),
        ("mechscape.preprocess.curve_engine", "mechscape.science.curves.engine"),
        ("mechscape.core.model", "mechscape.models.channels"),
        ("mechscape.align.register", "mechscape.application.registration"),
        ("mechscape.server.app", "mechscape.api.app"),
    ],
)
def test_compatibility_module_identity(old, new):
    assert importlib.import_module(old) is importlib.import_module(new)
