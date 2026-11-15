"""Recoverable legacy writes. Store data is never assumed to be transactional.

Legacy store mutations retain a bounded-memory preimage; metadata-only writes
retain only their workspace. Unpublished append-only artifacts may remain after
rollback, but are never activated. Recovery always runs under the project lease.
"""

from __future__ import annotations
import json
import re
import shutil
from pathlib import Path
from uuid import uuid4
from contextvars import ContextVar
from .atomic import atomic_json
from .locking import ProjectLease, runtime_path
from mechscape.errors import RecoveryRequiredError

active_transaction = ContextVar("mechscape_transaction", default=None)


def pending_transaction(path):
    journal = runtime_path(path) / "transaction.json"
    return json.loads(journal.read_text()) if journal.exists() else None


def require_clean(path):
    if pending_transaction(path):
        owner = active_transaction.get()
        if owner is not None and not owner.closed and owner.path == Path(path).resolve():
            return  # The active operation may read its own workspace under its lease.
        raise RecoveryRequiredError(
            "An interrupted write must be restored before opening this project",
            project_path=str(Path(path).resolve()),
        )


def recover(path):
    from .workspace import workspace_path

    path = Path(path).resolve()
    with ProjectLease(path):
        journal = runtime_path(path) / "transaction.json"
        if not journal.exists():
            return False
        record = json.loads(journal.read_text())
        if (
            not isinstance(record, dict)
            or not re.fullmatch(r"backup-[a-f0-9]{32}", str(record.get("backup", "")))
            or record.get("phase") not in {"preparing", "writing"}
            or record.get("scope") not in {"store", "workspace"}
            or type(record.get("workspace_existed")) is not bool
        ):
            raise RecoveryRequiredError(
                "Recovery journal is invalid; no files have been restored", project_path=str(path)
            )
        backup = runtime_path(path) / record["backup"]
        if backup.is_symlink() or not backup.resolve().is_relative_to(runtime_path(path).resolve()):
            raise RecoveryRequiredError(
                "Recovery preimage must be inside this project runtime", project_path=str(path)
            )
        if record["phase"] == "writing":
            if record["workspace_existed"] and (
                not (backup / "workspace.json").is_file()
                or (backup / "workspace.json").is_symlink()
            ):
                raise RecoveryRequiredError(
                    "Recovery workspace preimage is missing", project_path=str(path)
                )
            if record["scope"] == "store":
                if not (backup / "store").is_dir() or (backup / "store").is_symlink():
                    raise RecoveryRequiredError(
                        "Recovery preimage is missing; retain the journal and restore a backup"
                    )
                # Readers use the same lease and cannot observe restoration.
                if path.exists():
                    shutil.rmtree(path)
                shutil.copytree(backup / "store", path)
            target = workspace_path(path)
            if record["workspace_existed"]:
                temporary = target.with_name(".recovery-" + uuid4().hex + ".tmp")
                try:
                    shutil.copyfile(backup / "workspace.json", temporary)
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
            else:
                target.unlink(missing_ok=True)
        journal.unlink()
        shutil.rmtree(backup, ignore_errors=True)
        return True


class ProjectTransaction:
    def __init__(self, path, scope="workspace"):
        self.path, self.scope = Path(path).resolve(), scope
        self.deferred = False
        self.closed = False

    def __enter__(self):
        from .workspace import workspace_path

        if pending_transaction(self.path):
            raise RecoveryRequiredError(
                "Nested mutations are not supported; compose them as pipeline steps"
            )
        self.directory = runtime_path(self.path)
        self.backup = self.directory / ("backup-" + uuid4().hex)
        self.backup.mkdir(parents=True)
        self.journal = self.directory / "transaction.json"
        workspace = workspace_path(self.path)
        record = dict(
            backup=self.backup.name,
            phase="preparing",
            scope=self.scope,
            workspace_existed=workspace.exists(),
        )
        atomic_json(self.journal, record)
        try:
            if workspace.exists():
                shutil.copyfile(workspace, self.backup / "workspace.json")
            if self.scope == "store":
                size = sum(
                    p.stat().st_size
                    for p in self.path.rglob("*")
                    if p.is_file() and not p.name.startswith("._")
                )
                if shutil.disk_usage(self.directory).free < size + 64 * 1024 * 1024:
                    raise OSError(
                        "Insufficient free disk space for a recoverable legacy store mutation"
                    )
                shutil.copytree(
                    self.path, self.backup / "store", ignore=shutil.ignore_patterns("._*")
                )
            record["phase"] = "writing"
            atomic_json(self.journal, record)
            self._token = active_transaction.set(self)
        except BaseException:
            recover(self.path)
            raise
        return self

    def __exit__(self, exc_type, *_):
        if self.closed:
            return
        if exc_type:
            recover(self.path)
        else:
            self.journal.unlink()
            shutil.rmtree(self.backup, ignore_errors=True)
        self.closed = True
        try:
            active_transaction.reset(self._token)
        except ValueError:
            pass  # Deferred jobs can finish in a child execution context.
