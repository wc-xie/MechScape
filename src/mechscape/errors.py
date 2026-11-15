"""Stable SDK exceptions. Transport adapters translate these at their boundary."""


class MechScapeError(Exception):
    """Base error for supported project operations."""


class ProjectBusyError(MechScapeError):
    """Another operation owns this project's writer lease."""


class ReadOnlyError(MechScapeError):
    """A mutation was requested on a read-only project."""


class ConflictError(MechScapeError):
    """A preview or reference no longer matches the project revision."""


class RecoveryRequiredError(MechScapeError):
    """An interrupted mutation must be recovered before continuing."""

    def __init__(self, message, *, project_path=None):
        super().__init__(message)
        self.project_path = project_path


class OperationUnavailableError(MechScapeError):
    """An operation has not been explicitly registered in this session."""


class CancelledError(MechScapeError):
    """Execution stopped at a cancellation checkpoint."""
