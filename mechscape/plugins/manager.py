"""Validate and install local plugin archives without executing their contents."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, Field, field_validator, model_validator


PLUGIN_API_VERSION = "1.0"
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
MAX_MEMBERS = 4096
_ID = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)+$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.]+)?$")


class PluginCapability(BaseModel):
    id: str
    kind: Literal["importer", "registration", "analysis"]
    name: str
    description: str = ""
    input_modalities: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def namespaced_id(cls, value: str) -> str:
        if not _ID.fullmatch(value):
            raise ValueError("capability id must be lowercase and namespaced")
        return value

    @field_validator("name")
    @classmethod
    def capability_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("capability name is required")
        return value.strip()


class PluginManifest(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    id: str
    name: str
    publisher: str
    version: str
    api_version: Literal["1.0"] = "1.0"
    host_api_min: str = "1.0"
    host_api_max: str = "1.0"
    platforms: list[Literal["darwin-arm64", "win32-x64"]]
    wheel: str
    wheel_sha256: str
    capabilities: list[PluginCapability]
    permissions: list[Literal["selected_sources_read", "project_observations_read"]] = Field(default_factory=list)
    resources: dict[str, int] = Field(default_factory=lambda: {"memory_mb": 2048, "timeout_seconds": 300})

    @field_validator("id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        if not _ID.fullmatch(value):
            raise ValueError("plugin id must be lowercase and namespaced")
        if value.startswith("org.mechscape."):
            raise ValueError("org.mechscape is reserved for bundled capabilities")
        return value

    @field_validator("name", "publisher")
    @classmethod
    def required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("plugin name and publisher are required")
        return value.strip()

    @field_validator("version")
    @classmethod
    def valid_version(cls, value: str) -> str:
        if not _VERSION.fullmatch(value):
            raise ValueError("plugin version must be semver-like")
        return value

    @field_validator("wheel_sha256")
    @classmethod
    def valid_hash(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("wheel_sha256 must be a lowercase SHA-256 digest")
        return value

    @field_validator("host_api_min", "host_api_max")
    @classmethod
    def valid_api_range(cls, value: str) -> str:
        if not re.fullmatch(r"\d+\.\d+", value):
            raise ValueError("host API range must use major.minor versions")
        return value

    @model_validator(mode="after")
    def validate_capabilities(self) -> "PluginManifest":
        if not self.capabilities:
            raise ValueError("plugin has no capabilities")
        ids = [item.id for item in self.capabilities]
        if len(ids) != len(set(ids)) or any(not item.startswith(self.id + ".") for item in ids):
            raise ValueError("capability ids must be unique and prefixed by plugin id")
        if not self.platforms:
            raise ValueError("plugin must declare a platform")
        if tuple(map(int, self.host_api_min.split("."))) > tuple(map(int, self.host_api_max.split("."))):
            raise ValueError("host API minimum exceeds maximum")
        for key, value in self.resources.items():
            maximum = {"memory_mb": 8192, "timeout_seconds": 3600}.get(key)
            if maximum is None or type(value) is not int or not 0 < value <= maximum:
                raise ValueError("resources exceed supported memory or time limits")
        return self


def plugin_home() -> Path:
    override = os.environ.get("MECHSCAPE_PLUGIN_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MechScape" / "plugins"
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MechScape" / "plugins"


def sandbox_status() -> dict[str, str | bool]:
    # A process boundary is not a security boundary. Only platform hosts that
    # attest containment may ever change this result to available.
    return {
        "available": False,
        "reason": "OS-sandboxed Python worker host is not installed; third-party execution is disabled",
    }


def _member_name(name: str) -> PurePosixPath:
    if "\\" in name or "\x00" in name or ":" in name or name.startswith("/"):
        raise ValueError("archive contains an unsafe path")
    path = PurePosixPath(name)
    if not path.parts or any(part in {".", "..", ""} for part in path.parts):
        raise ValueError("archive contains an unsafe path")
    return path


def _validated_archive(archive: ZipFile, *, wheel: bool = False) -> None:
    members = archive.infolist()
    if len(members) > MAX_MEMBERS or sum(item.file_size for item in members) > MAX_UNPACKED_BYTES:
        raise ValueError("plugin archive exceeds size or member limits")
    seen: set[str] = set()
    for item in members:
        path = _member_name(item.filename)
        if item.filename in seen:
            raise ValueError("archive contains duplicate members")
        seen.add(item.filename)
        mode = (item.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise ValueError("archive contains a symbolic link")
        if mode not in {0, stat.S_IFREG, stat.S_IFDIR}:
            raise ValueError("archive contains a special file")
        if wheel:
            lower = item.filename.lower()
            if lower.endswith((".so", ".dylib", ".dll", ".pyd", ".exe")):
                raise ValueError("native binaries are not supported in plugins")
            if ".data/scripts/" in lower:
                raise ValueError("plugin wheels cannot contain install scripts")
            if "entry_points.txt" in path.parts:
                raise ValueError("plugin wheels cannot declare entry points")


def inspect_package(path: str | Path) -> tuple[PluginManifest, str, bytes]:
    source = Path(path)
    if source.suffix != ".mscape-plugin" or not source.is_file():
        raise ValueError("choose a .mscape-plugin file")
    if source.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("plugin package is too large")
    try:
        package_bytes = source.read_bytes()
        from io import BytesIO

        with ZipFile(BytesIO(package_bytes)) as archive:
            _validated_archive(archive)
            if set(archive.namelist()) != {"plugin.json", next((name for name in archive.namelist() if name.endswith(".whl")), "")}:
                raise ValueError("package must contain only plugin.json and one wheel")
            manifest_bytes = archive.read("plugin.json")
            if len(manifest_bytes) > 256 * 1024:
                raise ValueError("plugin manifest is too large")
            manifest = PluginManifest.model_validate_json(manifest_bytes)
            if manifest.wheel not in archive.namelist() or "/" in manifest.wheel:
                raise ValueError("declared wheel is missing")
            if not manifest.wheel.endswith("-py3-none-any.whl"):
                raise ValueError("only universal pure-Python wheels are accepted")
            wheel_bytes = archive.read(manifest.wheel)
            if hashlib.sha256(wheel_bytes).hexdigest() != manifest.wheel_sha256:
                raise ValueError("wheel hash does not match plugin manifest")
        with ZipFile(BytesIO(wheel_bytes)) as wheel_archive:
            _validated_archive(wheel_archive, wheel=True)
            metadata = [name for name in wheel_archive.namelist() if name.endswith(".dist-info/WHEEL")]
            if len(metadata) != 1:
                raise ValueError("wheel metadata is missing")
            wheel_info = wheel_archive.read(metadata[0]).decode("utf-8")
            if "Root-Is-Purelib: true" not in wheel_info or "Tag: py3-none-any" not in wheel_info:
                raise ValueError("wheel must declare pure Python and py3-none-any")
        return manifest, hashlib.sha256(package_bytes).hexdigest(), wheel_bytes
    except (BadZipFile, KeyError, UnicodeDecodeError, RuntimeError) as exc:
        raise ValueError(f"invalid plugin package: {exc}") from exc


class PluginManager:
    def __init__(self, root: Path | None = None):
        self.root = root or plugin_home()

    def install(self, source: str | Path) -> dict[str, Any]:
        manifest, package_hash, wheel_bytes = inspect_package(source)
        destination = self.root / manifest.id / manifest.version
        if destination.exists():
            raise FileExistsError(f"{manifest.id} {manifest.version} is already installed")
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".install-", dir=destination.parent))
        try:
            from io import BytesIO

            with ZipFile(BytesIO(wheel_bytes)) as wheel:
                wheel.extractall(staging / "python")
            (staging / "plugin.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
            (staging / "package.sha256").write_text(package_hash, encoding="ascii")
            staging.replace(destination)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        return self.describe(manifest.id, manifest.version)

    def describe(self, plugin_id: str, version: str) -> dict[str, Any]:
        if not _ID.fullmatch(plugin_id) or not _VERSION.fullmatch(version):
            raise ValueError("invalid plugin identity")
        location = self.root / plugin_id / version
        manifest = PluginManifest.model_validate_json((location / "plugin.json").read_text(encoding="utf-8"))
        sandbox = sandbox_status()
        platform = "darwin-arm64" if sys.platform == "darwin" else "win32-x64" if sys.platform == "win32" else "unsupported"
        host_version = tuple(map(int, PLUGIN_API_VERSION.split(".")))
        compatible = (
            manifest.api_version == PLUGIN_API_VERSION
            and tuple(map(int, manifest.host_api_min.split("."))) <= host_version
            <= tuple(map(int, manifest.host_api_max.split(".")))
            and platform in manifest.platforms
        )
        return {
            **manifest.model_dump(),
            "package_sha256": (location / "package.sha256").read_text(encoding="ascii"),
            "execution_available": bool(sandbox["available"]) and compatible,
            "health": "incompatible" if not compatible else "unavailable" if not sandbox["available"] else "ready",
            "health_reason": "This package does not support this MechScape API or platform" if not compatible else sandbox["reason"],
            "compatible": compatible,
        }

    def list_installed(self) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        result = []
        for manifest_path in self.root.glob("*/*/plugin.json"):
            try:
                result.append(self.describe(manifest_path.parent.parent.name, manifest_path.parent.name))
            except (OSError, ValueError) as exc:
                result.append({
                    "id": manifest_path.parent.parent.name,
                    "name": manifest_path.parent.parent.name,
                    "publisher": "Unknown",
                    "version": manifest_path.parent.name,
                    "api_version": "",
                    "host_api_min": "",
                    "host_api_max": "",
                    "platforms": [],
                    "capabilities": [],
                    "permissions": [],
                    "package_sha256": "",
                    "execution_available": False,
                    "health": "corrupt",
                    "health_reason": str(exc),
                    "compatible": False,
                })
        return sorted(result, key=lambda item: (item["id"], item["version"]))

    def remove(self, plugin_id: str, version: str) -> None:
        if not _ID.fullmatch(plugin_id) or not _VERSION.fullmatch(version):
            raise ValueError("invalid plugin identity")
        location = self.root / plugin_id / version
        if not (location / "plugin.json").is_file():
            raise FileNotFoundError("plugin version is not installed")
        shutil.rmtree(location)
