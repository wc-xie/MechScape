"""Channel + unit vocabulary."""

import pytest

from mechscape.models.channels import (
    CHANNEL_VOCAB,
    UnknownUnitError,
    normalize_channel,
    to_canonical_unit,
)


def test_unit_conversion_to_canonical():
    assert to_canonical_unit("kPa") == ("Pa", 1e3)
    assert to_canonical_unit("nN") == ("N", 1e-9)
    assert to_canonical_unit("µm")[0] == "m"
    assert to_canonical_unit("") == ("", 1.0)


def test_unknown_unit_raises():
    with pytest.raises(UnknownUnitError):
        to_canonical_unit("unknown")
    with pytest.raises(UnknownUnitError):
        to_canonical_unit(None)
    with pytest.raises(UnknownUnitError):
        to_canonical_unit("bananas")


@pytest.mark.parametrize(
    "raw, unit, expected",
    [
        ("Young-Modulus_trace", "kPa", "young_modulus"),
        ("Elasticity", "Pa", "young_modulus"),
        ("Storage Modulus E'", "Pa", "storage_modulus"),
        ("Loss Modulus E''", "Pa", "loss_modulus"),
        ("Loss Tan", "-", "loss_tangent"),
        ("Adhesion [N]", "N", "adhesion"),
        ("measuredHeight", "nm", "height"),
        ("vDeflection", "V", "v_deflection"),
    ],
)
def test_normalize_channel_maps_quantity(raw, unit, expected):
    ch = normalize_channel(raw, unit)
    assert ch.name == expected
    assert ch.name in CHANNEL_VOCAB
    assert ch.unit == CHANNEL_VOCAB[expected].canonical_unit


def test_normalize_channel_rejects_wrong_unit_for_quantity():
    with pytest.raises(UnknownUnitError):
        normalize_channel("Young's Modulus", "nN")  # force unit for a pressure quantity


def test_normalize_channel_rejects_unknown_quantity():
    with pytest.raises(ValueError):
        normalize_channel("wibble_signal", "Pa")


def test_model_validation():
    ch = normalize_channel("young_modulus", "Pa", model="hertz")
    assert ch.model == "hertz"
    with pytest.raises(ValueError):
        normalize_channel("young_modulus", "Pa", model="sls")  # not a contact model
