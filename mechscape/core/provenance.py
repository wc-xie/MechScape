"""
Provenance records for pipeline op runs.

Each stage op appends an :class:`OpRecord` to the store so a ``.mscape.zarr``
is independently interpretable and a run is auditable (RFC §5.7 "full
provenance recorded into the store's uns").  Records live in
``sdata.tables["mech"].uns["provenance"][<op>]`` and, mirrored, in
``sdata.attrs["mechscape"]["provenance"]``.
"""

from __future__ import annotations

import getpass
import platform
import socket
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from mechscape import __version__


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class OpRecord(BaseModel):
    """One executed pipeline op."""

    op: str                                   # "tilt_merge" | "build_layer" | "register"
    op_version: str                           # semantic version of the op implementation
    mechscape_version: str = __version__
    timestamp: str = Field(default_factory=_now)
    params: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)     # paths, file counts, hashes
    outputs: dict[str, Any] = Field(default_factory=dict)    # element names, shapes
    metrics: dict[str, Any] = Field(default_factory=dict)    # QC numbers
    content_hash: str | None = None           # hash(inputs + params) for cache skipping
    host: dict[str, str] = Field(
        default_factory=lambda: {
            "user": _safe(getpass.getuser),
            "hostname": _safe(socket.gethostname),
            "platform": platform.platform(),
            "python": platform.python_version(),
        }
    )

    def to_jsonable(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def _safe(fn) -> str:
    try:
        return str(fn())
    except Exception:
        return "unknown"


def record_op(uns: dict[str, Any], record: OpRecord) -> None:
    """Insert/replace ``record`` under ``uns['provenance'][record.op]`` (list, newest last)."""
    prov = uns.setdefault("provenance", {})
    history = prov.setdefault(record.op, [])
    if not isinstance(history, list):
        history = [history]
    history.append(record.to_jsonable())
    prov[record.op] = history
