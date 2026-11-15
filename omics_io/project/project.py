"""
MechScape Project Data Model

Defines MechScapeProject, ProjectSample, ProjectLayer, WorkflowStep, StepStatus.
No Qt or napari imports — pure Python data model.
"""

from __future__ import annotations

import yaml
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class ProjectLayer:
    """One OmicsLayer entry within a ProjectSample."""

    type: str           # e.g. "Mechanomics"
    path: Path          # relative to project file; resolved by load()
    role: str = "none"  # fixed | moving | reference | none
    _loaded: Optional[Any] = field(default=None, init=False, repr=False, compare=False)

    # ------------------------------------------------------------------
    def load(self, project_dir: Path) -> Any:
        """Load and return the SpatialOmicsLayer; caches in _loaded."""
        if self._loaded is not None:
            return self._loaded
        from omics_io.plugins import get_omics_registry
        abs_path = project_dir / self.path
        registry = get_omics_registry()
        self._loaded = registry.load(abs_path)
        return self._loaded

    def is_loaded(self) -> bool:
        return self._loaded is not None

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "path": str(self.path),
            "role": self.role,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProjectLayer":
        return cls(
            type=str(data.get("type", "")),
            path=Path(str(data.get("path", ""))),
            role=str(data.get("role", "none")),
        )


@dataclass
class ProjectSample:
    """A single biological sample with one or more ProjectLayers."""

    id: str
    label: str
    group: str
    layers: List[ProjectLayer] = field(default_factory=list)

    # ------------------------------------------------------------------
    def get_layer(self, omics_type: str) -> Optional[ProjectLayer]:
        for layer in self.layers:
            if layer.type.lower() == omics_type.lower():
                return layer
        return None

    def load_all_layers(self, project_dir: Path) -> None:
        for layer in self.layers:
            try:
                layer.load(project_dir)
            except Exception as exc:
                print(f"[MechScape] Warning: could not load {layer.type} for {self.id}: {exc}")

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "group": self.group,
            "layers": [layer.to_dict() for layer in self.layers],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProjectSample":
        return cls(
            id=str(data.get("id", "")),
            label=str(data.get("label", "")),
            group=str(data.get("group", "")),
            layers=[ProjectLayer.from_dict(l) for l in data.get("layers", [])],
        )


@dataclass
class WorkflowStep:
    """One node in the workflow DAG."""

    id: str
    type: str                           # "registration" | "labeling"
    method: str = ""                    # e.g. "contour_icp"
    source: str = ""                    # "<sample_id>/<omics_type>"
    target: str = ""
    layers: List[str] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)
    depends_on: List[str] = field(default_factory=list)
    status: StepStatus = StepStatus.PENDING
    result: Optional[Any] = None

    # ------------------------------------------------------------------
    def is_ready(self, completed_ids: set) -> bool:
        """True when all dependencies are in completed_ids."""
        return all(dep in completed_ids for dep in self.depends_on)

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "depends_on": list(self.depends_on),
            "status": self.status.value,
        }
        if self.method:
            d["method"] = self.method
        if self.source:
            d["source"] = self.source
        if self.target:
            d["target"] = self.target
        if self.layers:
            d["layers"] = list(self.layers)
        if self.params:
            d["params"] = dict(self.params)
        if self.result is not None:
            d["result"] = self.result
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowStep":
        return cls(
            id=str(data.get("id", "")),
            type=str(data.get("type", "")),
            method=str(data.get("method", "")),
            source=str(data.get("source", "")),
            target=str(data.get("target", "")),
            layers=list(data.get("layers", [])),
            params=dict(data.get("params") or {}),
            depends_on=list(data.get("depends_on", [])),
            status=StepStatus(data.get("status", "pending")),
            result=data.get("result"),
        )


class MechScapeProject:
    """
    Top-level project container.  Loaded from / saved to a .mechscape.yaml file.

    All public mutating methods call save() automatically to checkpoint state.
    """

    _REQUIRED_KEY = "mechscape_project"

    def __init__(
        self,
        path: Path,
        name: str,
        version: str = "1.0",
        samples: Optional[List[ProjectSample]] = None,
        steps: Optional[List[WorkflowStep]] = None,
        output_dir: Path = Path("outputs"),
        export_formats: Optional[List[str]] = None,
        analysis_params: Optional[Dict[str, Any]] = None,
        created_at: Optional[datetime] = None,
        modified_at: Optional[datetime] = None,
    ) -> None:
        self.path = Path(path)
        self.name = name
        self.version = version
        self.samples: List[ProjectSample] = samples or []
        self.steps: List[WorkflowStep] = steps or []
        self.output_dir = Path(output_dir)
        self.export_formats: List[str] = export_formats or ["yaml", "csv"]
        self.analysis_params: Dict[str, Any] = analysis_params or {}
        self.created_at = created_at or datetime.now()
        self.modified_at = modified_at or datetime.now()

    # ------------------------------------------------------------------
    # Properties / lookups
    # ------------------------------------------------------------------

    @property
    def project_dir(self) -> Path:
        return self.path.parent

    def get_sample(self, sample_id: str) -> Optional[ProjectSample]:
        for s in self.samples:
            if s.id == sample_id:
                return s
        return None

    def resolve_layer_ref(self, ref: str) -> Optional[ProjectLayer]:
        """Resolve '<sample_id>/<omics_type>' to a ProjectLayer."""
        parts = ref.split("/", 1)
        if len(parts) != 2:
            return None
        sample = self.get_sample(parts[0])
        if sample is None:
            return None
        return sample.get_layer(parts[1])

    def load_all_layers(self) -> None:
        for sample in self.samples:
            sample.load_all_layers(self.project_dir)

    def get_step(self, step_id: str) -> Optional[WorkflowStep]:
        for step in self.steps:
            if step.id == step_id:
                return step
        return None

    def get_completed_step_ids(self) -> set:
        return {s.id for s in self.steps if s.status in (StepStatus.DONE, StepStatus.SKIPPED)}

    def get_pending_steps(self) -> List[WorkflowStep]:
        return [s for s in self.steps if s.status == StepStatus.PENDING]

    # ------------------------------------------------------------------
    # State mutation
    # ------------------------------------------------------------------

    def mark_step(
        self,
        step_id: str,
        status: StepStatus,
        result: Optional[Any] = None,
    ) -> None:
        step = self.get_step(step_id)
        if step is None:
            raise KeyError(f"No step with id '{step_id}'")
        step.status = status
        if result is not None:
            step.result = result
        self.modified_at = datetime.now()
        self.save()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        return {
            self._REQUIRED_KEY: {
                "version": self.version,
                "name": self.name,
                "created_at": self.created_at.isoformat(),
                "modified_at": self.modified_at.isoformat(),
                "samples": [s.to_dict() for s in self.samples],
                "workflow": {
                    "steps": [st.to_dict() for st in self.steps],
                },
                "analysis": {
                    "output_dir": str(self.output_dir),
                    "export_formats": list(self.export_formats),
                    "parameters": dict(self.analysis_params),
                },
            }
        }

    def save(self, path: Optional[Path] = None) -> None:
        save_path = Path(path) if path else self.path
        save_path.parent.mkdir(parents=True, exist_ok=True)
        with open(save_path, "w", encoding="utf-8") as f:
            yaml.dump(self.to_dict(), f, allow_unicode=True, sort_keys=False)

    @classmethod
    def load(cls, path: Path) -> "MechScapeProject":
        path = Path(path)
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        if not isinstance(raw, dict) or cls._REQUIRED_KEY not in raw:
            raise ValueError(
                f"'{path}' is not a valid MechScape project file "
                f"(missing top-level key '{cls._REQUIRED_KEY}')"
            )

        return cls._from_dict(path, raw[cls._REQUIRED_KEY])

    @classmethod
    def _from_dict(cls, path: Path, data: Dict[str, Any]) -> "MechScapeProject":
        analysis = data.get("analysis") or {}
        workflow = data.get("workflow") or {}

        return cls(
            path=path,
            name=str(data.get("name", "")),
            version=str(data.get("version", "1.0")),
            samples=[ProjectSample.from_dict(s) for s in data.get("samples", [])],
            steps=[WorkflowStep.from_dict(s) for s in workflow.get("steps", [])],
            output_dir=Path(analysis.get("output_dir", "outputs")),
            export_formats=list(analysis.get("export_formats", ["yaml", "csv"])),
            analysis_params=dict(analysis.get("parameters") or {}),
            created_at=datetime.fromisoformat(data["created_at"])
                       if "created_at" in data else datetime.now(),
            modified_at=datetime.fromisoformat(data["modified_at"])
                        if "modified_at" in data else datetime.now(),
        )

    @classmethod
    def create_new(
        cls,
        path: Path,
        name: str,
        output_dir: Path = Path("outputs"),
    ) -> "MechScapeProject":
        """Create a blank project and save it."""
        proj = cls(path=path, name=name, output_dir=output_dir)
        proj.save()
        return proj

    def __repr__(self) -> str:
        return (
            f"MechScapeProject(name={self.name!r}, samples={len(self.samples)}, "
            f"steps={len(self.steps)}, path={self.path})"
        )
