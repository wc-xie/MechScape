"""Cross-process, reentrant leases on a canonical store identity.

The lock file remains on disk. OS locks, not PID files, determine ownership.
Context-local reentrancy works across asyncio.to_thread without sharing leases
between independent requests. Never remove a live lock file.
"""

from __future__ import annotations
from contextvars import ContextVar
from pathlib import Path
import os
import threading
from mechscape.errors import ProjectBusyError

_owned: ContextVar[dict | None] = ContextVar("mechscape_project_leases", default=None)


def runtime_path(store_path):
    path = Path(store_path).expanduser().resolve()
    return path.with_name(path.name + ".runtime")


class ProjectLease:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.key = str(self.path)
        self._root = None
        self._token = None

    def __enter__(self):
        owned = _owned.get() or {}
        if self.key in owned and owned[self.key]._count > 0:
            self._root = owned[self.key]
            with self._root._guard:
                self._root._count += 1
            return self
        directory = runtime_path(self.path)
        directory.mkdir(parents=True, exist_ok=True)
        self._file = (directory / "project.lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                if self._file.read(1) == b"":
                    self._file.write(b"0")
                    self._file.flush()
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._file.close()
            raise ProjectBusyError(f"Project is busy: {self.path}") from exc
        self._guard = threading.Lock()
        self._count = 1
        self._root = self
        self._token = _owned.set({**owned, self.key: self})
        return self

    def __exit__(self, *_):
        root = self._root
        if root is None:
            return
        with root._guard:
            root._count -= 1
            if root._count == 0:
                if os.name == "nt":
                    import msvcrt

                    root._file.seek(0)
                    msvcrt.locking(root._file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(root._file.fileno(), fcntl.LOCK_UN)
                root._file.close()
        if self._token is not None:
            try:
                _owned.reset(self._token)
            except ValueError:
                # A retained background-job lease can finish in a child context.
                # Closed roots are ignored on the next acquisition.
                pass
        self._root = None
