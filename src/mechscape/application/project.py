"""Supported project facade. Scientific work is delegated to application services."""

from __future__ import annotations
from pathlib import Path
import shutil
import tempfile
from typing import TYPE_CHECKING, Iterable, Iterator, Literal

if TYPE_CHECKING:
    from anndata import AnnData
    from mechscape.models.project import CurveBundle, ProjectSummary
    from mechscape.application.runtime import RunHandle
    from .pipeline import Pipeline
from mechscape.errors import ConflictError, ReadOnlyError
from mechscape.models.execution import Candidate, ObservationQuery, RunRecord
from mechscape.io.locking import ProjectLease, runtime_path
from mechscape.io.transactions import require_clean
from mechscape.io.atomic import atomic_json
from mechscape.application.runtime import execute, revision, RunContext


class Project:
    """An explicitly read-only or editable project handle. Use as a context manager."""

    def __init__(self, path, mode="r", temporary=None):
        if mode not in {"r", "r+"}:
            raise ValueError("mode must be 'r' or 'r+'")
        from mechscape.io.project_root import resolve_store
        from mechscape.application.builtins import catalog

        self.path = resolve_store(path)
        self.read_only = mode == "r"
        self.operations = catalog()
        self._temporary = temporary
        self._closed = False
        self._cached_store = None
        self._handles = []
        from mechscape.io.transactions import pending_transaction

        if not self.path.is_dir() and not pending_transaction(self.path):
            raise FileNotFoundError(self.path)
        if (self.path.parent / "snapshot.json").exists() and not self.read_only:
            raise ReadOnlyError("Snapshot is read-only; create an editable copy first")

    @classmethod
    def open(cls, path: str | Path, mode: Literal["r", "r+"] = "r") -> Project:
        path = Path(path).expanduser().resolve()
        if path.suffix == ".mscape" and path.is_file():
            if mode != "r":
                raise ReadOnlyError("Snapshot is read-only; create an editable copy first")
            from mechscape.io.snapshot import extract_snapshot

            temporary = tempfile.TemporaryDirectory(prefix="mechscape-sdk-snapshot-")
            destination = Path(temporary.name) / "snapshot"
            try:
                return cls(extract_snapshot(path, destination), mode, temporary)
            except BaseException:
                temporary.cleanup()
                raise
        return cls(path, mode)

    @classmethod
    def create(cls, path: str | Path, *, sample_id: str) -> Project:
        from uuid import uuid4
        from mechscape.io.store import MechStore
        from mechscape.models.config import MechPipelineConfig
        from mechscape.samples import _atomic_yaml
        from mechscape.models.samples import SampleManifest

        path = Path(path).expanduser().resolve()
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise FileExistsError("Create requires a new or empty sample directory")
        path.mkdir(parents=True, exist_ok=True)
        store = MechStore.create(path / "data.mscape.zarr", sample_id)
        sample = SampleManifest(id=uuid4().hex[:16], name=sample_id, study_id="", study_name="")
        _atomic_yaml(
            path / "sample.yaml", dict(dataset_root=".", sample=sample.model_dump(mode="json"))
        )
        config = MechPipelineConfig(sample_id=sample_id, store_path=Path("data.mscape.zarr"))
        _atomic_yaml(
            path / "project.yaml",
            dict(
                sample_project=dict(
                    schema_version="1.0",
                    sample_uid=sample.id,
                    acquisition_id="",
                    sample_manifest="sample.yaml",
                ),
                mechscape_project=config.model_dump(mode="json", by_alias=True),
            ),
        )
        return cls(store.path, "r+")

    def _ensure_open(self):
        if self._closed:
            raise ValueError("Project is closed")

    @property
    def needs_recovery(self):
        from mechscape.io.transactions import pending_transaction

        return pending_transaction(self.path) is not None

    @property
    def summary(self) -> ProjectSummary:
        from mechscape.application.projects import summarize

        with ProjectLease(self.path):
            require_clean(self.path)
            self._reload()
            return summarize(self._store(), read_only=self.read_only)

    def _store(self):
        self._ensure_open()
        if self._cached_store is None:
            from mechscape.io.store import MechStore

            self._cached_store = MechStore.open(self.path)
        return self._cached_store

    def _reload(self):
        self._cached_store = None

    @property
    def revision(self):
        with ProjectLease(self.path):
            require_clean(self.path)
            return revision(self.path)

    @property
    def results(self) -> list[RunRecord]:
        """Immutable SDK records; custom results also appear in desktop analyses."""
        self._ensure_open()
        directory = runtime_path(self.path) / "runs"
        records = []
        for p in sorted(directory.glob("*.json")):
            if p.name.startswith("._") or p.name.endswith(".events.json"):
                continue
            record = RunRecord.model_validate_json(p.read_text())
            if record.status in {"running", "queued"}:
                # Probe without taking ownership away from a live executor.
                try:
                    with ProjectLease(self.path):
                        record.status = "interrupted"
                except Exception:
                    pass
            records.append(record)
        return records

    def run(
        self,
        operation: str | Pipeline,
        parameters: dict | None = None,
        *,
        inputs=None,
        callback=None,
        cache=False,
        resume=None,
        force=False,
        qc=True,
    ) -> RunRecord:
        """Execute a registered operation ID or a declarative Pipeline."""
        self._ensure_open()
        from .pipeline import Pipeline

        if isinstance(operation, Pipeline):
            return operation._run(
                self, callback=callback, resume=resume, cache=cache, force=force, qc=qc
            )
        if resume is not None:
            raise ValueError("Use a pipeline checkpoint ID to resume")
        return execute(
            self, operation, parameters, inputs, callback=callback, cache=cache, force=force, qc=qc
        )

    def submit(
        self,
        operation: str | Pipeline,
        parameters: dict | None = None,
        *,
        inputs=None,
        callback=None,
        cache=False,
    ) -> RunHandle:
        self._ensure_open()
        from .pipeline import Pipeline

        if isinstance(operation, Pipeline):
            handle = operation._submit(self, callback=callback, cache=cache)
        else:
            handle = execute(
                self, operation, parameters, inputs, background=True, callback=callback, cache=cache
            )
        self._handles.append(handle)
        return handle

    def query(self, query: ObservationQuery | dict | None = None, **kwargs) -> dict:
        query = ObservationQuery.model_validate(query or kwargs)
        return self.run("project.query", query.model_dump(mode="json")).result

    def curves(
        self, site_ids: Iterable[str], *, curve_index: int | None = None, include_preprocessing=True
    ) -> Iterator[CurveBundle]:
        """Iterate bounded curve bundles, one site at a time."""
        from mechscape.io.curves import curve_bundle

        for site_id in site_ids:
            with ProjectLease(self.path):
                require_clean(self.path)
                self._reload()
                value = curve_bundle(
                    self._store(), site_id, curve_index, include_preprocessing=include_preprocessing
                )
            yield value

    def to_anndata(self, layer_id: str = "mech") -> AnnData:
        """Return a detached copy. Mutating it never writes the project."""
        with ProjectLease(self.path):
            require_clean(self.path)
            self._reload()
            from mechscape.application.processing.features import parameter_table

            if layer_id == "mech":
                return parameter_table(self._store()).copy()
            return self._store().sdata.tables[layer_id].copy()

    def preview(
        self, operation: str, parameters: dict | None = None, *, _context=None
    ) -> Candidate:
        import threading

        spec = self.operations.get(operation)
        if spec.preview is None:
            raise ValueError(f"{operation} has no preview")
        params = spec.parameters.model_validate(parameters or {})
        with ProjectLease(self.path):
            require_clean(self.path)
            self._reload()
            before = revision(self.path)
            record = RunRecord(operation=spec.id, operation_version=spec.version)
            context = _context or RunContext(self, record, threading.Event(), lambda **_: None)
            context.check_cancelled()
            # Legacy mechanomics registration writes transforms: isolate its preview.
            if spec.id == "mechanomics.register":
                with tempfile.TemporaryDirectory(prefix="mechscape-registration-preview-") as temp:
                    copied = Path(temp) / "data.mscape.zarr"
                    shutil.copytree(self.path, copied, ignore=shutil.ignore_patterns("._*"))
                    with Project.open(copied, mode="r+") as shadow:
                        shadow_context = RunContext(shadow, record, context._cancel, context._emit)
                        result = spec.preview(shadow_context, params, {})
            else:
                result = spec.preview(context, params, {})
            context.check_cancelled()
            candidate = Candidate(
                operation=spec.id,
                operation_version=spec.version,
                revision=before,
                parameters=params.model_dump(mode="json"),
                result=result,
            )
            if not self.read_only:
                atomic_json(
                    runtime_path(self.path) / "candidates" / f"{candidate.id}.json",
                    candidate.model_dump(mode="json"),
                )
            return candidate

    def commit(
        self, candidate: Candidate | str, *, expected_revision: str | None = None
    ) -> RunRecord:
        if self.read_only:
            raise ReadOnlyError("Open with mode='r+' to commit")
        identifier = candidate.id if isinstance(candidate, Candidate) else str(candidate)
        if not __import__("re").fullmatch(r"[a-f0-9]{16}", identifier):
            raise ValueError("Invalid candidate ID")
        # Always reload the retained candidate; caller edits cannot alter the preview.
        path = runtime_path(self.path) / "candidates" / f"{identifier}.json"
        retained = Candidate.model_validate_json(path.read_text())
        if retained.operation_version != self.operations.get(retained.operation).version:
            raise ConflictError("The operation implementation changed; preview again")
        if expected_revision is not None and expected_revision != retained.revision:
            raise ConflictError("Expected revision differs from preview")
        return execute(
            self,
            retained.operation,
            retained.parameters,
            expected_revision=retained.revision,
            preview_result=retained.result,
        )

    def export(self, output, *, format="csv", **kwargs):
        return self.run("project.export", dict(output=str(output), format=format, **kwargs)).result

    def recover(self):
        if self.read_only:
            raise ReadOnlyError("Recovery requires an editable project handle")
        from mechscape.io.transactions import recover

        value = recover(self.path)
        self._reload()
        return value

    def create_editable_copy(self, destination: str | Path) -> Project:
        from mechscape.io.workspace import load_workspace, save_workspace

        destination = Path(destination).expanduser().resolve()
        if destination.exists():
            raise FileExistsError(destination)
        destination.mkdir(parents=True)
        with ProjectLease(self.path):
            require_clean(self.path)
            shutil.copytree(
                self.path, destination / "data.mscape.zarr", ignore=shutil.ignore_patterns("._*")
            )
            save_workspace(destination / "data.mscape.zarr", load_workspace(self.path))
            for folder in ["runs", "pipelines"]:
                source = runtime_path(self.path) / folder
                if source.is_dir():
                    shutil.copytree(source, runtime_path(destination / "data.mscape.zarr") / folder)
        return Project.open(destination / "data.mscape.zarr", mode="r+")

    def close(self):
        for handle in self._handles:
            if handle._future is not None and not handle._future.done():
                try:
                    handle.wait()
                except BaseException:
                    pass
        self._cached_store = None
        self._closed = True
        if self._temporary:
            self._temporary.cleanup()
            self._temporary = None

    def __enter__(self):
        self._ensure_open()
        return self

    def __exit__(self, *_):
        self.close()
