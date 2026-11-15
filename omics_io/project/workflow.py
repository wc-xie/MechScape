"""
MechScape Workflow Engine

Executes the ordered DAG of registration and labeling steps defined in a
MechScapeProject.  Supports both interactive (napari viewer) and headless modes.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .project import MechScapeProject, ProjectLayer, StepStatus, WorkflowStep


class CyclicDependencyError(Exception):
    """Raised when the workflow DAG contains a cycle."""


@dataclass
class StepResult:
    step_id: str
    status: StepStatus
    payload: Any = None
    error: Optional[str] = None
    duration: float = 0.0


class WorkflowEngine:
    """
    Execute pending workflow steps for a MechScapeProject.

    interactive=True  — docks plugin widgets into the napari viewer and marks
                        the step RUNNING; the user manually triggers completion.
    interactive=False — registration / labeling steps are marked SKIPPED
                        (no headless ICP API available yet).
    """

    def __init__(
        self,
        project: MechScapeProject,
        viewer: Optional[Any] = None,
        interactive: bool = False,
        on_step_start: Optional[Callable[[WorkflowStep], None]] = None,
        on_step_done: Optional[Callable[[WorkflowStep, StepResult], None]] = None,
    ) -> None:
        self.project = project
        self.viewer = viewer
        self.interactive = interactive
        self.on_step_start = on_step_start
        self.on_step_done = on_step_done

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_all_pending(
        self, step_ids: Optional[List[str]] = None
    ) -> Dict[str, StepResult]:
        """
        Run all pending steps in topological order.

        Args:
            step_ids: Subset of step IDs to run.  None = all pending.

        Returns:
            Mapping of step_id → StepResult.
        """
        pending = self.project.get_pending_steps()
        if step_ids is not None:
            pending = [s for s in pending if s.id in step_ids]

        ordered = self.get_execution_order(
            step_ids=[s.id for s in pending] if step_ids else None
        )

        results: Dict[str, StepResult] = {}
        for step in ordered:
            if step.status != StepStatus.PENDING:
                continue
            completed = self.project.get_completed_step_ids()
            if not step.is_ready(completed):
                result = StepResult(
                    step_id=step.id,
                    status=StepStatus.SKIPPED,
                    error="Dependency not satisfied",
                )
                self.project.mark_step(step.id, StepStatus.SKIPPED)
                results[step.id] = result
                continue
            result = self.run_step(step.id)
            results[step.id] = result
        return results

    def run_step(self, step_id: str) -> StepResult:
        """Run a single step by ID."""
        step = self.project.get_step(step_id)
        if step is None:
            return StepResult(
                step_id=step_id,
                status=StepStatus.FAILED,
                error=f"Step '{step_id}' not found",
            )
        if self.on_step_start:
            self.on_step_start(step)

        self.project.mark_step(step_id, StepStatus.RUNNING)
        result = self._execute_step(step)

        if result.status != StepStatus.RUNNING:
            self.project.mark_step(step_id, result.status, result.payload)

        if self.on_step_done:
            self.on_step_done(step, result)
        return result

    def skip_step(self, step_id: str) -> None:
        """Mark a step as skipped."""
        self.project.mark_step(step_id, StepStatus.SKIPPED)

    def get_execution_order(
        self, step_ids: Optional[List[str]] = None
    ) -> List[WorkflowStep]:
        """Return steps in topological (Kahn's BFS) order."""
        all_steps = self.project.steps
        if step_ids is not None:
            id_set = set(step_ids)
            all_steps = [s for s in all_steps if s.id in id_set]
        return self._topological_sort(all_steps)

    # ------------------------------------------------------------------
    # Internal execution dispatch
    # ------------------------------------------------------------------

    def _execute_step(self, step: WorkflowStep) -> StepResult:
        t0 = time.monotonic()
        try:
            if step.type == "registration":
                result = self._run_registration_step(step)
            elif step.type == "labeling":
                result = self._run_labeling_step(step)
            else:
                result = StepResult(
                    step_id=step.id,
                    status=StepStatus.FAILED,
                    error=f"Unknown step type: {step.type!r}",
                )
        except Exception as exc:
            import traceback
            result = StepResult(
                step_id=step.id,
                status=StepStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}",
            )
        result.duration = time.monotonic() - t0
        return result

    def _run_registration_step(self, step: WorkflowStep) -> StepResult:
        if not self.interactive or self.viewer is None:
            return StepResult(
                step_id=step.id,
                status=StepStatus.SKIPPED,
                error="Registration requires interactive mode with a napari viewer.",
            )

        try:
            import sys
            from pathlib import Path
            _PROJECT_ROOT = Path(__file__).resolve().parents[3]
            if str(_PROJECT_ROOT) not in sys.path:
                sys.path.insert(0, str(_PROJECT_ROOT))

            source_layer = self.project.resolve_layer_ref(step.source)
            target_layer = self.project.resolve_layer_ref(step.target)

            ref_layers: List[Optional[ProjectLayer]] = []
            if source_layer:
                ref_layers.append(source_layer)
            if target_layer and target_layer is not source_layer:
                ref_layers.append(target_layer)

            configs = self._build_configs(ref_layers)

            if step.method in ("contour_icp", "contour"):
                from util.registration_plugins.contour_plugin import ContourPlugin
                plugin = ContourPlugin()
            else:
                return StepResult(
                    step_id=step.id,
                    status=StepStatus.FAILED,
                    error=f"Unknown registration method: {step.method!r}",
                )

            widget = plugin.get_widget(self.viewer, configs)
            self.viewer.window.add_dock_widget(widget, name=f"Reg: {step.id}")
            return StepResult(step_id=step.id, status=StepStatus.RUNNING, payload=widget)

        except Exception as exc:
            import traceback
            return StepResult(
                step_id=step.id,
                status=StepStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}",
            )

    def _run_labeling_step(self, step: WorkflowStep) -> StepResult:
        if not self.interactive or self.viewer is None:
            return StepResult(
                step_id=step.id,
                status=StepStatus.SKIPPED,
                error="Labeling requires interactive mode with a napari viewer.",
            )

        try:
            import sys
            from pathlib import Path
            _PROJECT_ROOT = Path(__file__).resolve().parents[3]
            if str(_PROJECT_ROOT) not in sys.path:
                sys.path.insert(0, str(_PROJECT_ROOT))

            layer_refs = step.layers or []
            project_layers = [
                self.project.resolve_layer_ref(ref) for ref in layer_refs
            ]
            configs = self._build_configs(
                [pl for pl in project_layers if pl is not None]
            )

            from util.registration_plugins.niche_labeling_plugin import NicheLabelingPlugin
            plugin = NicheLabelingPlugin()
            widget = plugin.get_widget(self.viewer, configs)
            self.viewer.window.add_dock_widget(widget, name=f"Label: {step.id}")
            return StepResult(step_id=step.id, status=StepStatus.RUNNING, payload=widget)

        except Exception as exc:
            import traceback
            return StepResult(
                step_id=step.id,
                status=StepStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}",
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_configs(self, layers: List[Optional[ProjectLayer]]) -> List[Dict]:
        """Build the registration-plugin config list from ProjectLayers."""
        _DISPLAY_NAMES = {
            "MechanomicsLayer": "AFM",
            "SpatialTranscriptomicsLayer": "Transcriptomics",
            "SpatialMetabolomicsLayer": "Metabolomics",
            "MultiplexIFLayer": "MultiplexIF",
        }
        configs = []
        for pl in layers:
            if pl is None or not pl.is_loaded():
                continue
            omics_layer = pl._loaded
            type_name = type(omics_layer).__name__
            configs.append(
                {
                    "path": self.project.project_dir / pl.path,
                    "data": omics_layer,
                    "type": type_name,
                    "display_name": _DISPLAY_NAMES.get(type_name, type_name),
                }
            )
        return configs

    def _topological_sort(self, steps: List[WorkflowStep]) -> List[WorkflowStep]:
        """Kahn's BFS topological sort; raises CyclicDependencyError on cycles."""
        id_to_step = {s.id: s for s in steps}
        in_degree: Dict[str, int] = {s.id: 0 for s in steps}

        for step in steps:
            for dep in step.depends_on:
                if dep in in_degree:
                    in_degree[step.id] += 1

        queue = [s for s in steps if in_degree[s.id] == 0]
        result: List[WorkflowStep] = []

        while queue:
            current = queue.pop(0)
            result.append(current)
            for step in steps:
                if current.id in step.depends_on and step.id in in_degree:
                    in_degree[step.id] -= 1
                    if in_degree[step.id] == 0:
                        queue.append(step)

        if len(result) < len(steps):
            cycle_ids = [s.id for s in steps if s not in result]
            raise CyclicDependencyError(
                f"Cyclic dependency detected among steps: {cycle_ids}"
            )

        return result
