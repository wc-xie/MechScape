"""Portable execution contracts; no transports, imports, or executable payloads."""

from __future__ import annotations
from typing import Any, Literal
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from .project import utc_now


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResultBundle(Parameters):
    """Host-readable custom results. Tables are records with explicit column names."""

    values: dict[str, JsonValue] = Field(default_factory=dict)
    tables: dict[str, list[dict[str, JsonValue]]] = Field(default_factory=dict)
    units: dict[str, str] = Field(default_factory=dict)
    coordinate_system: str | None = None
    observation_ids: list[str] = Field(default_factory=list)


class InputRef(Parameters):
    step: str
    output: str = "result"


class PipelineStep(Parameters):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    operation: str = Field(pattern=r"^[a-z][a-z0-9_]*(?:[.-][a-z][a-z0-9_]*)*$")
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    inputs: dict[str, InputRef] = Field(default_factory=dict)
    after: list[str] = Field(default_factory=list)
    operation_version: str | None = None


class PipelineDocument(Parameters):
    schema_version: Literal["1.0"] = "1.0"
    name: str = "Pipeline"
    steps: list[PipelineStep] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def graph(self):
        by_id = {step.id: step for step in self.steps}
        if len(by_id) != len(self.steps):
            raise ValueError("Pipeline step IDs must be unique")
        visited = set()
        while len(visited) < len(self.steps):
            ready = {
                step.id
                for step in self.steps
                if step.id not in visited
                and all(ref.step in visited for ref in step.inputs.values())
                and set(step.after) <= visited
            }
            if not ready:
                raise ValueError("Pipeline has a cycle or an unknown input step")
            visited.update(ready)
        return self


class RunRecord(Parameters):
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(default_factory=lambda: uuid4().hex[:16])
    operation: str
    operation_version: str
    status: Literal[
        "queued", "running", "done", "failed", "cancelled", "interrupted", "skipped"
    ] = "queued"
    parameters: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    created_at: str = Field(default_factory=utc_now)
    finished_at: str | None = None


class JobEvent(Parameters):
    job_id: str
    sequence: int
    status: str
    message: str = ""
    progress: float | None = Field(None, ge=0, le=1)
    metrics: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=utc_now)


class Candidate(Parameters):
    id: str = Field(default_factory=lambda: uuid4().hex[:16])
    operation: str
    operation_version: str = ""
    revision: str
    parameters: dict[str, Any]
    result: dict[str, Any]


class ObservationQuery(Parameters):
    layer_id: str = "mech"
    channels: list[str] = Field(default_factory=list)
    site_ids: list[str] | None = None
    bbox: tuple[float, float, float, float] | None = None
    frame: str = "source"
    offset: int = Field(0, ge=0)
    limit: int = Field(5000, ge=1, le=100000)
    frequency_hz: float | None = None
    include_excluded: bool = False
