"""Explicit operation registration. Saved recipes never load Python modules."""

from __future__ import annotations
from dataclasses import dataclass, field
import importlib.metadata
import hashlib
import inspect
import re
from typing import Callable
from pydantic import BaseModel
from mechscape.errors import OperationUnavailableError
from mechscape.models.execution import ResultBundle


@dataclass(frozen=True)
class OperationSpec:
    id: str
    version: str
    parameters: type[BaseModel]
    handler: Callable
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ("result",)
    mutates: bool = True
    scope: str = "workspace"
    preview: Callable | None = None
    custom: bool = False
    fingerprint: str | None = None
    cacheable: bool = False
    implementation: dict = field(default_factory=dict)

    def describe(self):
        return dict(
            id=self.id,
            version=self.version,
            parameters=self.parameters.model_json_schema(),
            inputs=list(self.inputs),
            outputs=list(self.outputs),
            mutates=self.mutates,
            supports_preview=self.preview is not None,
            custom=self.custom,
            cacheable=self.cacheable,
        )


class OperationCatalog:
    def __init__(self):
        self._operations = {}
        self._aliases = {}

    def add(self, spec, aliases=()):
        if spec.id in self._operations or spec.id in self._aliases:
            raise ValueError(f"Duplicate operation: {spec.id}")
        self._operations[spec.id] = spec
        for alias in aliases:
            if alias in self._operations or alias in self._aliases:
                raise ValueError(f"Duplicate operation alias: {alias}")
            self._aliases[alias] = spec.id
        return spec

    def get(self, operation):
        try:
            return self._operations[self._aliases.get(operation, operation)]
        except KeyError:
            raise OperationUnavailableError(
                f"Operation {operation!r} is unavailable; register its implementation explicitly"
            ) from None

    def list(self):
        return [spec.describe() for spec in self._operations.values()]

    def register(self, operation_id, version, parameters, function, *, inputs=(), cacheable=False):
        """Register trusted local code. No discovery, entry-point loading, or eval."""
        if not re.fullmatch(r"[a-z][a-z0-9_]*(?:[.-][a-z][a-z0-9_]*)+", operation_id):
            raise ValueError("Custom operation IDs must be namespaced")
        if operation_id.startswith(("mechscape.", "mechanomics.", "spatial.", "project.")):
            raise ValueError("This operation namespace is reserved for built-ins")
        if not version or not issubclass(parameters, BaseModel) or not callable(function):
            raise ValueError("Custom steps require a version, parameter model, and callable")
        try:
            code = inspect.getsource(function)
            fingerprint = hashlib.sha256(code.encode()).hexdigest()
        except (OSError, TypeError):
            fingerprint = None
        implementation = dict(
            module=getattr(function, "__module__", ""),
            qualname=getattr(function, "__qualname__", ""),
        )
        distributions = importlib.metadata.packages_distributions().get(
            implementation["module"].split(".")[0], []
        )
        implementation["packages"] = {
            name: importlib.metadata.version(name) for name in distributions
        }

        def handler(context, params, values):
            result = function(values, params, context)
            if not isinstance(result, ResultBundle):
                result = ResultBundle.model_validate(result)
            return result.model_dump(mode="json")

        return self.add(
            OperationSpec(
                operation_id,
                version,
                parameters,
                handler,
                tuple(inputs),
                custom=True,
                fingerprint=fingerprint,
                cacheable=cacheable and fingerprint is not None,
                implementation=implementation,
            )
        )
