"""Plugin packages are validated as data and are never imported by the sidecar."""

from __future__ import annotations

import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from mechscape.plugins.manager import PluginManager, inspect_package
from mechscape.io.store import MechStore
from mechscape.io.workspace import load_workspace
from mechscape.server.app import create_app


def _package(tmp_path, *, wheel_members=None, manifest_changes=None, package_members=None):
    members = wheel_members or {
        "example_plugin/__init__.py": b"raise RuntimeError('must not execute')",
        "example_plugin-1.0.0.dist-info/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    wheel_buffer = BytesIO()
    with ZipFile(wheel_buffer, "w") as wheel:
        for name, content in members.items():
            wheel.writestr(name, content)
    wheel_bytes = wheel_buffer.getvalue()
    manifest = {
        "schema_version": "1.0",
        "id": "org.example.plugin",
        "name": "Example",
        "publisher": "Example Lab",
        "version": "1.0.0",
        "api_version": "1.0",
        "platforms": ["darwin-arm64", "win32-x64"],
        "wheel": "example_plugin-1.0.0-py3-none-any.whl",
        "wheel_sha256": hashlib.sha256(wheel_bytes).hexdigest(),
        "capabilities": [{"id": "org.example.plugin.analysis", "kind": "analysis", "name": "Example analysis"}],
        "permissions": ["project_observations_read"],
    }
    manifest.update(manifest_changes or {})
    target = tmp_path / "example.mscape-plugin"
    with ZipFile(target, "w") as archive:
        archive.writestr("plugin.json", json.dumps(manifest))
        archive.writestr(manifest["wheel"], wheel_bytes)
        for name, content in (package_members or {}).items():
            archive.writestr(name, content)
    return target


def test_install_is_metadata_only_and_fail_closed(tmp_path):
    package = _package(tmp_path)
    manager = PluginManager(tmp_path / "installed")
    installed = manager.install(package)

    assert installed["id"] == "org.example.plugin"
    assert installed["health"] == "unavailable"
    assert installed["execution_available"] is False
    assert (manager.root / "org.example.plugin" / "1.0.0" / "python" / "example_plugin" / "__init__.py").is_file()
    assert len(manager.list_installed()) == 1
    manager.remove("org.example.plugin", "1.0.0")
    assert manager.list_installed() == []


@pytest.mark.parametrize("wheel_members,package_members,manifest_changes", [
    (None, {"../outside": b"bad"}, None),
    ({"example_plugin/native.so": b"bad", "example_plugin-1.0.0.dist-info/WHEEL": b"Root-Is-Purelib: true\nTag: py3-none-any\n"}, None, None),
    (None, None, {"wheel_sha256": "0" * 64}),
    (None, None, {"capabilities": [{"id": "other.analysis", "kind": "analysis", "name": "Bad"}]}),
    (None, None, {"id": "org.mechscape.forged"}),
])
def test_rejects_unsafe_packages(tmp_path, wheel_members, package_members, manifest_changes):
    package = _package(tmp_path, wheel_members=wheel_members, package_members=package_members, manifest_changes=manifest_changes)
    with pytest.raises(ValueError):
        inspect_package(package)


def test_plugin_api_reports_unavailable_worker(tmp_path, monkeypatch):
    from mechscape.plugins import manager as plugin_manager

    monkeypatch.setattr(plugin_manager, "plugin_home", lambda: tmp_path / "installed")
    package = _package(tmp_path)
    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})
    assert client.post("/plugins", json={"path": str(package)}).status_code == 200
    catalog = client.get("/plugins").json()
    assert catalog["sandbox"]["available"] is False
    installed = next(item for item in catalog["plugins"] if item["id"] == "org.example.plugin")
    assert installed["capabilities"][0]["kind"] == "analysis"
    assert client.post("/plugins", json={"path": str(package)}).status_code == 409
    assert client.delete("/plugins/org.example.plugin/1.0.0").status_code == 200


def test_project_cannot_enable_plugin_without_os_sandbox(tmp_path, monkeypatch):
    from mechscape.plugins import manager as plugin_manager

    monkeypatch.setattr(plugin_manager, "plugin_home", lambda: tmp_path / "installed")
    package = _package(tmp_path)
    PluginManager().install(package)
    store = MechStore.create(tmp_path / "project.mscape.zarr", "project")
    client = TestClient(create_app(token="test-token"))
    client.headers.update({"Authorization": "Bearer test-token"})
    key = client.post("/projects", json={"store_path": str(store.path)}).json()["key"]

    response = client.put(f"/projects/{key}/plugins/org.example.plugin/1.0.0", json={"enabled": True})
    assert response.status_code == 409
    assert load_workspace(store.path).enabled_plugins == []
