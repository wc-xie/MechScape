from __future__ import annotations
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
Modality = Literal["mechanomics", "histology", "multiplex_if", "spatial_transcriptomics", "spatial_metabolomics", "single_cell"]
Relationship = Literal["unknown", "same_section", "serial_section", "same_specimen", "reference"]
class AcquisitionSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str
    modality: Modality
    path: str
    projects: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    relationship: Relationship = "unknown"
    association_basis: str = "sample_folder"
    section_id: str = ""
    pixel_size_um: float | None = Field(None, gt=0, allow_inf_nan=False)

    @field_validator("path")
    @classmethod
    def relative_path(cls, value: str) -> str:
        # Manifest references use POSIX separators, including on Windows where
        # a slash-rooted native Path has no drive and is not considered absolute.
        reference = PurePosixPath(value)
        if not value or "\\" in value or reference.is_absolute() or PureWindowsPath(value).drive or ".." in reference.parts:
            raise ValueError("Source paths must be relative to the dataset root and cannot escape it")
        return value

    @field_validator("projects", "images")
    @classmethod
    def relative_paths(cls, values: list[str]) -> list[str]:
        return [cls.relative_path(value) for value in values]


class SampleManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str = Field(min_length=1, max_length=200)
    study_id: str
    study_name: str
    tissue: str = ""
    group: str = ""
    specimen_id: str = ""
    section_id: str = ""
    condition: str = ""
    notes: str = ""
    acquisitions: list[AcquisitionSource] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Sample name cannot be empty")
        return value.strip()

    @model_validator(mode="after")
    def unique_acquisitions(self):
        if len({source.id for source in self.acquisitions}) != len(self.acquisitions):
            raise ValueError("Acquisition IDs must be unique within a sample")
        return self


class StudyManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=r"^[a-f0-9]{16}$")
    name: str
    samples: list[str] = Field(max_length=5000)
    reference_sources: list[AcquisitionSource] = Field(default_factory=list)


class LibraryManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    samples: list[str] = Field(max_length=5000)
    studies: list[str] = Field(default_factory=list, max_length=500)


class SampleBinding(BaseModel):
    """Project-pinned identity; remains readable when the catalog is offline."""
    model_config = ConfigDict(extra="forbid")
    manifest_path: str
    dataset_root: str
    acquisition_id: str
    sample: SampleManifest
