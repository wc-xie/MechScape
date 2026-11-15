"""Transport-neutral, durable execution with cooperative cancellation."""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import threading
from typing import Callable
from mechscape import __version__
from mechscape.errors import CancelledError, ConflictError, ReadOnlyError
from mechscape.io.atomic import atomic_json
from mechscape.io.locking import ProjectLease, runtime_path
from mechscape.io.transactions import ProjectTransaction, require_clean
from mechscape.models.execution import JobEvent, RunRecord
from mechscape.models.project import utc_now

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mechscape")


def environment():
    versions = {}
    for name in [
        "numpy",
        "scipy",
        "pandas",
        "anndata",
        "spatialdata",
        "zarr",
        "scikit-learn",
        "SimpleITK",
    ]:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "unavailable"
    return dict(
        mechscape=__version__,
        python=platform.python_version(),
        platform=platform.platform(),
        packages=versions,
        threads={
            key: os.environ.get(key)
            for key in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"]
        },
    )


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False, default=str).encode()
    ).hexdigest()


def revision(path):
    """Conservative content revision. Scientific artifacts retain their own hashes."""
    from mechscape.io.workspace import load_workspace

    path = Path(path)
    result = hashlib.sha256()
    for file in sorted(path.rglob("*")):
        if not file.is_file() or file.name.startswith("._"):
            continue
        result.update(file.relative_to(path).as_posix().encode())
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                result.update(block)
    doc = load_workspace(path).model_dump(mode="json")
    for key in ["analyses", "view_state", "cohorts"]:
        doc.pop(key, None)
    result.update(json.dumps(doc, sort_keys=True).encode())
    return result.hexdigest()


class RunContext:
    """Capabilities supplied to registered operations, without a transport dependency."""

    def __init__(self, project, record, cancel, emit, preview_result=None):
        self.project, self.record = project, record
        self._cancel, self._emit = cancel, emit
        self.preview_result = preview_result

    @property
    def store(self):
        return self.project._store()

    @property
    def force(self):
        return bool(self.record.provenance.get("force", False))

    @property
    def qc(self):
        return bool(self.record.provenance.get("qc", True))

    def check_cancelled(self):
        if self._cancel.is_set():
            raise CancelledError("Operation cancelled")

    def cancelled(self):
        return self._cancel.is_set()

    def progress(self, message="", progress=None, **metrics):
        self.check_cancelled()
        self._emit(message=message, progress=progress, metrics=metrics)


class RunHandle:
    """A running operation. Completed records are persisted independently of this handle."""

    def __init__(self, record, cancel, events):
        self._record, self._cancel, self._events = record, cancel, events
        self._future = None

    @property
    def id(self):
        return self._record.id

    @property
    def status(self):
        return self._record.status

    def cancel(self):
        self._cancel.set()

    def wait(self, timeout=None):
        return self._future.result(timeout) if self._future else self._record

    def events(self, after=0):
        return [event.model_copy(deep=True) for event in self._events if event.sequence > after]


def execute(
    project,
    operation,
    parameters=None,
    inputs=None,
    *,
    background=False,
    callback: Callable | None = None,
    cache=False,
    expected_revision=None,
    cancel_event=None,
    force=False,
    qc=True,
    preview_result=None,
):
    spec = project.operations.get(operation)
    params = spec.parameters.model_validate(parameters or {})
    values = inputs or {}
    if set(values) != set(spec.inputs):
        raise ValueError(f"{spec.id} requires named inputs {list(spec.inputs)}")
    if project.read_only and spec.mutates:
        raise ReadOnlyError("Open this project with mode='r+' to write results")
    # Background submissions validate availability and parameters before returning.
    record = RunRecord(
        operation=spec.id,
        operation_version=spec.version,
        parameters=params.model_dump(mode="json"),
        inputs=values,
    )
    events, cancel = [], cancel_event or threading.Event()
    handle = RunHandle(record, cancel, events)

    def work():
        directory = runtime_path(project.path) / "runs"

        def persist():
            # Read-only queries do not write a ledger or modify source projects.
            if not project.read_only:
                atomic_json(directory / f"{record.id}.json", record.model_dump(mode="json"))

        def emit(**data):
            event = JobEvent(
                job_id=record.id, sequence=len(events) + 1, status=record.status, **data
            )
            events.append(event)
            if not project.read_only:
                atomic_json(
                    directory / f"{record.id}.events.json",
                    [e.model_dump(mode="json") for e in events],
                )
            if callback:
                callback(event.model_copy(deep=True))

        try:
            with ProjectLease(project.path):
                require_clean(project.path)
                project._reload()
                current = (
                    revision(project.path) if spec.mutates or cache or expected_revision else None
                )
                if expected_revision is not None and current != expected_revision:
                    raise ConflictError("Project changed; preview again before committing")
                record.provenance = dict(
                    environment=environment(),
                    input_revision=current,
                    function={
                        **(
                            spec.implementation
                            or dict(module=getattr(spec.handler, "__module__", ""))
                        ),
                        "code_sha256": spec.fingerprint,
                    },
                    cacheable=bool(spec.cacheable and (not spec.custom or spec.fingerprint)),
                )
                record.provenance["force"] = force
                record.provenance["qc"] = qc
                cache_key = digest(
                    dict(
                        operation=spec.id,
                        version=spec.version,
                        parameters=record.parameters,
                        inputs=values,
                        revision=current,
                        environment=record.provenance["environment"],
                        code=spec.fingerprint,
                    )
                )
                record.provenance["cache_key"] = cache_key
                if cache and spec.cacheable and not force:
                    for old in project.results:
                        if old.status == "done" and old.provenance.get("cache_key") == cache_key:
                            record.status, record.result = "skipped", old.result
                            record.provenance["reused_run_id"] = old.id
                            record.finished_at = utc_now()
                            persist()
                            return record
                record.status = "running"
                persist()
                emit(message="Started")
                context = RunContext(project, record, cancel, emit, preview_result)
                context.check_cancelled()
                with (
                    ProjectTransaction(project.path, spec.scope) if spec.mutates else nullcontext()
                ):
                    result = spec.handler(context, params, values)
                    context.check_cancelled()
                    # Disallow NaN and unserializable custom payloads before publication.
                    record.result = json.loads(json.dumps(result, allow_nan=False, default=str))
                    if spec.custom:
                        from .services import publish_custom_result

                        publish_custom_result(context.store, record)
                    record.status = "done"
                    record.finished_at = utc_now()
                    persist()
            emit(message="Completed")
            return record
        except BaseException as exc:
            record.status = (
                "cancelled"
                if isinstance(exc, (CancelledError, InterruptedError, KeyboardInterrupt))
                else "failed"
            )
            record.error, record.finished_at = f"{type(exc).__name__}: {exc}", utc_now()
            persist()
            emit(message=record.error)
            project._reload()
            raise

    if background:
        handle._future = _executor.submit(work)
        return handle
    return work()
