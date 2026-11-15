"""Core domain model — no GUI, no IO backends."""

from mechscape.models.channels import (
    CHANNEL_VOCAB,
    ChannelSpec,
    MechChannel,
    UnknownUnitError,
    normalize_channel,
    to_canonical_unit,
)
from mechscape.models.provenance import OpRecord, record_op

__all__ = [
    "CHANNEL_VOCAB",
    "ChannelSpec",
    "MechChannel",
    "UnknownUnitError",
    "normalize_channel",
    "to_canonical_unit",
    "OpRecord",
    "record_op",
]
