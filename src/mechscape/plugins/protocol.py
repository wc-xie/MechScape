"""Versioned messages for a future OS-sandboxed worker host.

These contracts do not start workers. The sidecar must never use them to load
plugin code directly; platform hosts must attest containment before dispatch.
"""

from __future__ import annotations

import json
import struct
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


MAX_JSON_FRAME = 1024 * 1024


class InputHandle(BaseModel):
    id: str
    kind: Literal["selected_source", "observations", "image_tiles", "curve_batches"]
    read_only: Literal[True] = True
    size_bytes: int = Field(ge=0)


class PluginJobCommand(BaseModel):
    protocol_version: Literal["1.0"] = "1.0"
    job_id: str
    plugin_id: str
    plugin_version: str
    capability_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    inputs: list[InputHandle] = Field(default_factory=list)
    seed: int = 0

    @field_validator("capability_id")
    @classmethod
    def owned_capability(cls, value: str, info) -> str:
        plugin_id = info.data.get("plugin_id")
        if plugin_id and not value.startswith(f"{plugin_id}."):
            raise ValueError("capability does not belong to plugin")
        return value


class ArtifactProposal(BaseModel):
    id: str
    kind: Literal["table", "image", "transform_candidate", "analysis_result"]
    format: Literal["arrow", "ome-zarr", "json"]
    sha256: str
    size_bytes: int = Field(ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("sha256")
    @classmethod
    def valid_hash(cls, value: str) -> str:
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise ValueError("artifact requires a lowercase SHA-256 digest")
        return value


class PluginJobEvent(BaseModel):
    protocol_version: Literal["1.0"] = "1.0"
    job_id: str
    sequence: int = Field(ge=0)
    kind: Literal["progress", "artifact", "complete", "error"]
    message: str = ""
    progress: float | None = Field(None, ge=0, le=1)
    artifact: ArtifactProposal | None = None


def frame_json(message: BaseModel) -> bytes:
    payload = message.model_dump_json().encode("utf-8")
    if len(payload) > MAX_JSON_FRAME:
        raise ValueError("plugin JSON frame is too large")
    return struct.pack("<I", len(payload)) + payload


def parse_json_frame(frame: bytes) -> dict[str, Any]:
    if len(frame) < 4:
        raise ValueError("plugin frame is truncated")
    size = struct.unpack("<I", frame[:4])[0]
    if size > MAX_JSON_FRAME or len(frame) != size + 4:
        raise ValueError("plugin frame length is invalid")
    result = json.loads(frame[4:])
    if not isinstance(result, dict):
        raise ValueError("plugin frame must contain a JSON object")
    return result
