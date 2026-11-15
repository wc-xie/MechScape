"""
Mechanomics channel + unit controlled vocabulary.

Replaces the free-text ``Channel.type`` / ``'unknown'`` units in the legacy
``tools/Mechanomics_layer_generator.py`` (``_map_channel_properties`` /
``get_default_channels``).  Every channel that lands in an ``AnnData.var`` row
is validated here: its quantity is recognised, its unit is converted to a
canonical SI unit, and a truly unknown unit raises instead of silently
becoming the string ``"unknown"``.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Source = Literal["raw", "fitted", "derived", "integrated", "calculated"]
FitModel = Literal[
    "hertz", "sneddon", "jkr",           # contact mechanics
    "kelvin_voigt", "maxwell", "sls", "power_law",  # rheology constitutive
]


class UnknownUnitError(ValueError):
    """Raised when a channel unit cannot be resolved to a canonical unit."""


# --------------------------------------------------------------------------- #
# Unit registry: alias -> (canonical unit, multiplicative factor to canonical)
# --------------------------------------------------------------------------- #
_UNIT_TABLE: dict[str, tuple[str, float]] = {
    # pressure / modulus  -> Pa
    "pa": ("Pa", 1.0), "npm2": ("Pa", 1.0), "n/m^2": ("Pa", 1.0),
    "kpa": ("Pa", 1e3), "mpa": ("Pa", 1e6), "gpa": ("Pa", 1e9),
    # force -> N
    "n": ("N", 1.0), "mn": ("N", 1e-3), "un": ("N", 1e-6), "µn": ("N", 1e-6),
    "nn": ("N", 1e-9), "pn": ("N", 1e-12),
    # length -> m
    "m": ("m", 1.0), "mm": ("m", 1e-3), "um": ("m", 1e-6), "µm": ("m", 1e-6),
    "nm": ("m", 1e-9), "a": ("m", 1e-10), "å": ("m", 1e-10),
    # stiffness -> N/m
    "n/m": ("N/m", 1.0), "npm": ("N/m", 1.0), "mn/m": ("N/m", 1e-3),
    # energy -> J
    "j": ("J", 1.0), "fj": ("J", 1e-15), "aj": ("J", 1e-18),
    # time -> s
    "s": ("s", 1.0), "ms": ("s", 1e-3), "us": ("s", 1e-6), "µs": ("s", 1e-6),
    # frequency -> Hz
    "hz": ("Hz", 1.0), "khz": ("Hz", 1e3),
    # voltage -> V (raw deflection)
    "v": ("V", 1.0), "mv": ("V", 1e-3),
    # dimensionless
    "": ("", 1.0), "1": ("", 1.0), "unitless": ("", 1.0),
    "dimensionless": ("", 1.0), "ratio": ("", 1.0), "-": ("", 1.0),
}


def to_canonical_unit(unit: Optional[str]) -> tuple[str, float]:
    """
    Resolve ``unit`` to ``(canonical_unit, factor)`` such that
    ``value_canonical = value * factor``.

    Raises
    ------
    UnknownUnitError
        If the unit is missing, ``"unknown"``, or not in the registry.
    """
    if unit is None:
        raise UnknownUnitError("channel unit is None")
    key = unit.strip().lower().replace("μ", "µ")
    if key in ("unknown", "?", "na", "n/a"):
        raise UnknownUnitError(f"channel unit {unit!r} is not a real unit")
    if key not in _UNIT_TABLE:
        raise UnknownUnitError(
            f"unrecognised channel unit {unit!r} "
            f"(known: {sorted({v[0] for v in _UNIT_TABLE.values()})})"
        )
    return _UNIT_TABLE[key]


# --------------------------------------------------------------------------- #
# Channel vocabulary
# --------------------------------------------------------------------------- #
class ChannelSpec(BaseModel):
    """Canonical definition of one mechanical quantity."""

    name: str
    quantity: str                       # human label
    canonical_unit: str
    default_source: Source = "fitted"
    allowed_models: tuple[FitModel, ...] = ()
    aliases: tuple[str, ...] = ()        # regex fragments matched case-insensitively


_SPECS: list[ChannelSpec] = [
    ChannelSpec(name="young_modulus", quantity="Young's modulus", canonical_unit="Pa",
                default_source="fitted", allowed_models=("hertz", "sneddon", "jkr"),
                aliases=("young", "youngs", "elasticity", "elastic_modulus", r"\bE\b", "modulus")),
    ChannelSpec(name="storage_modulus", quantity="storage modulus E'", canonical_unit="Pa",
                default_source="fitted", allowed_models=("kelvin_voigt", "maxwell", "sls", "power_law"),
                aliases=("storage", "e_prime", "e'", "gprime", "g'")),
    ChannelSpec(name="loss_modulus", quantity="loss modulus E''", canonical_unit="Pa",
                default_source="fitted", allowed_models=("kelvin_voigt", "maxwell", "sls", "power_law"),
                aliases=("loss_mod", "e_double_prime", "e''", "gloss", "g''")),
    ChannelSpec(name="loss_tangent", quantity="loss tangent tan δ", canonical_unit="",
                default_source="fitted",
                aliases=("loss_tangent", "loss_tan", "tan_delta", "tandelta", "tan_d", "tand",
                         "tan_δ", "tandelta")),
    ChannelSpec(name="adhesion", quantity="adhesion force", canonical_unit="N",
                default_source="calculated", aliases=("adhesion", "pull_off", "pulloff")),
    ChannelSpec(name="stiffness", quantity="contact stiffness", canonical_unit="N/m",
                default_source="fitted", aliases=("stiffness", "spring_constant_contact")),
    ChannelSpec(name="deformation", quantity="indentation depth", canonical_unit="m",
                default_source="fitted", aliases=("deformation", "indentation", "delta_max")),
    ChannelSpec(name="height", quantity="height / topography", canonical_unit="m",
                default_source="raw",
                aliases=("height", "measuredheight", "measured_height", "capacitivesensor",
                         "capacitive", "topography", "contact_point_offset", "poc_height")),
    ChannelSpec(name="relaxation_time", quantity="relaxation time", canonical_unit="s",
                default_source="fitted", allowed_models=("sls", "maxwell", "kelvin_voigt"),
                aliases=("relaxation_time", "tau", "retardation_time")),
    ChannelSpec(name="power_law_exponent", quantity="power-law exponent", canonical_unit="",
                default_source="fitted", allowed_models=("power_law",),
                aliases=("power_law_exp", "plr_exponent", "alpha", "beta_exponent")),
    ChannelSpec(name="dissipation", quantity="dissipated energy", canonical_unit="J",
                default_source="integrated", aliases=("dissipation", "energy_dissipation", "hysteresis_area")),
    ChannelSpec(name="fit_residual_rms", quantity="fit residual RMS", canonical_unit="",
                default_source="calculated", aliases=("residual_rms", "residual", "rms_error", "chi2")),
    ChannelSpec(name="fit_r_squared", quantity="fit R²", canonical_unit="",
                default_source="calculated", aliases=("r_squared", "rsq", "r2", "coeff_determination")),
    ChannelSpec(name="frequency", quantity="modulation frequency", canonical_unit="Hz",
                default_source="raw", aliases=("frequency", "freq", "modulation_frequency")),
    ChannelSpec(name="force", quantity="force", canonical_unit="N",
                default_source="raw", aliases=("force", "setpoint_force")),
    ChannelSpec(name="v_deflection", quantity="vertical deflection", canonical_unit="V",
                default_source="raw", aliases=("vdeflection", "deflection", "v_deflection")),
    ChannelSpec(name="contact_point", quantity="contact-point height", canonical_unit="m",
                default_source="calculated", aliases=("contact_point", "poc", "cp_height")),
]

CHANNEL_VOCAB: dict[str, ChannelSpec] = {s.name: s for s in _SPECS}

# alias-regex -> spec name, longest patterns first so specific wins
_ALIAS_LOOKUP: list[tuple[re.Pattern[str], str]] = sorted(
    (
        (re.compile(frag, re.IGNORECASE), spec.name)
        for spec in _SPECS
        for frag in (spec.name, *spec.aliases)
    ),
    key=lambda t: -len(t[0].pattern),
)


def _match_quantity(raw_name: str) -> Optional[str]:
    cleaned = raw_name.strip().replace("-", "_").replace(" ", "_")
    for pattern, spec_name in _ALIAS_LOOKUP:
        if pattern.search(cleaned):
            return spec_name
    return None


# --------------------------------------------------------------------------- #
# Validated channel record (one AnnData.var row)
# --------------------------------------------------------------------------- #
class MechChannel(BaseModel):
    """A validated mechanomics channel, unit-normalised to canonical SI."""

    name: str                       # canonical vocab name
    raw_name: str                   # original instrument / TSV column name
    quantity: str
    unit: str                       # canonical unit
    source: Source
    model: Optional[FitModel] = None
    unit_factor: float = Field(1.0, description="multiply raw values by this to reach `unit`")
    description: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in CHANNEL_VOCAB:
            raise ValueError(f"{v!r} is not in CHANNEL_VOCAB")
        return v


def normalize_channel(
    raw_name: str,
    unit: Optional[str],
    *,
    source: Optional[Source] = None,
    model: Optional[FitModel] = None,
    description: Optional[str] = None,
    strict_name: bool = False,
) -> MechChannel:
    """
    Map an instrument / TSV channel to a validated :class:`MechChannel`.

    Parameters
    ----------
    raw_name
        Original channel name, e.g. ``"Young-Modulus_trace"`` or ``"E_storage"``.
    unit
        Original unit string; converted to the channel's canonical unit.
        ``None`` / ``"unknown"`` raises :class:`UnknownUnitError`.
    source, model
        Optional overrides; otherwise taken from the vocabulary spec.
    strict_name
        If True, an unrecognised ``raw_name`` raises; otherwise the value is
        kept under a generic ``fit_residual_rms``-style fallback is *not* done —
        instead a ``ValueError`` is raised (callers decide whether to skip).
    """
    spec_name = _match_quantity(raw_name)
    if spec_name is None:
        raise ValueError(
            f"channel {raw_name!r} does not match any known mechanical quantity; "
            f"add an alias to CHANNEL_VOCAB or drop the channel"
        )
    spec = CHANNEL_VOCAB[spec_name]

    canonical_unit, factor = to_canonical_unit(unit)
    if spec.canonical_unit and canonical_unit != spec.canonical_unit:
        raise UnknownUnitError(
            f"channel {raw_name!r} -> {spec_name}: unit {unit!r} resolves to "
            f"{canonical_unit!r}, expected {spec.canonical_unit!r}"
        )

    if model is not None and spec.allowed_models and model not in spec.allowed_models:
        raise ValueError(
            f"model {model!r} not allowed for {spec_name} (allowed: {spec.allowed_models})"
        )

    return MechChannel(
        name=spec_name,
        raw_name=raw_name,
        quantity=spec.quantity,
        unit=spec.canonical_unit or canonical_unit,
        source=source or spec.default_source,
        model=model,
        unit_factor=factor,
        description=description,
    )
