"""
Run the MechScape pipeline from a :class:`MechPipelineConfig`.

New projects use ``import_scans``; the older ``build_layer`` / ``import_qi``
stages remain supported for legacy project files.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from mechscape.application.registration import register
from mechscape.io.store import MechStore
from mechscape.application.processing.build_layer import build_layer
from mechscape.application.processing.import_qi import import_qi
from mechscape.application.processing.import_scans import import_scans
from mechscape.models.config import MechPipelineConfig
from mechscape.application.processing.tilt_merge import tilt_merge

_STAGES = ("tilt_merge", "import_scans", "build_layer", "import_qi", "register")


@dataclass
class StageOutcome:
    stage: str
    status: str                 # "done" | "skipped" | "failed" | "not_configured"
    seconds: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class RunReport:
    sample_id: str
    store_path: str
    stages: list[StageOutcome] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(s.status in ("done", "skipped", "not_configured") for s in self.stages)

    def summary(self) -> str:
        lines = [f"pipeline: {self.sample_id}  ->  {self.store_path}"]
        for s in self.stages:
            extra = f"  ({s.error})" if s.error else ""
            lines.append(f"  {s.stage:<12} {s.status:<15} {s.seconds:6.1f}s{extra}")
        return "\n".join(lines)


def run_pipeline(
    config: MechPipelineConfig,
    *,
    force: bool = False,
    only: Optional[list[str]] = None,
    qc: bool = True,
) -> RunReport:
    store = (
        MechStore.open(config.store_path)
        if config.store_path.exists()
        else MechStore.create(config.store_path, config.sample_id)
    )
    report = RunReport(sample_id=config.sample_id, store_path=str(config.store_path))
    stage_cfg = {
        "tilt_merge": config.tilt_merge,
        "import_scans": config.import_scans,
        "build_layer": config.build_layer,
        "import_qi": config.import_qi,
        "register": config.registration,
    }
    stage_fn = {
        "tilt_merge": tilt_merge,
        "import_scans": import_scans,
        "build_layer": build_layer,
        "import_qi": import_qi,
        "register": register,
    }

    for name in _STAGES:
        if only and name not in only:
            continue
        cfg = stage_cfg[name]
        if cfg is None:
            report.stages.append(StageOutcome(
                name,
                "skipped" if name in {"import_qi", "import_scans"} else "not_configured",
                metrics={"reason": "No high-resolution QI folder configured"} if name == "import_qi" else {},
            ))
            continue
        t0 = time.monotonic()
        try:
            metrics = stage_fn[name](store, cfg, force=force, qc=qc)
            status = "skipped" if metrics.get("skipped") else "done"
            report.stages.append(
                StageOutcome(name, status, time.monotonic() - t0, metrics)
            )
        except Exception as exc:  # keep going is not safe across stages -> stop
            import traceback

            report.stages.append(
                StageOutcome(name, "failed", time.monotonic() - t0,
                             error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}")
            )
            break

    store.manifest["last_run"] = {
        "stages": [{"stage": s.stage, "status": s.status, "seconds": round(s.seconds, 2)}
                   for s in report.stages],
    }
    store.persist_attrs()
    return report
