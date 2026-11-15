from __future__ import annotations
from mechscape.api.context import _unkey
from fastapi import Depends, HTTPException


def register_routes(app, context):
    auth = context.auth

    @app.get("/plugins", dependencies=[Depends(auth)])
    def list_plugins() -> dict:
        from mechscape.plugins.manager import PluginManager, sandbox_status
        from mechscape.plugins.builtin import builtin_catalog

        return {
            "plugins": builtin_catalog() + PluginManager().list_installed(),
            "sandbox": sandbox_status(),
        }

    context.list_plugins = list_plugins

    @app.post("/plugins", dependencies=[Depends(auth)])
    def install_plugin(body: dict) -> dict:
        from mechscape.plugins.manager import PluginManager

        path = str(body.get("path", "")).strip()
        if not path:
            raise HTTPException(422, "choose a local plugin package")
        try:
            return PluginManager().install(path)
        except FileExistsError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    context.install_plugin = install_plugin

    @app.delete("/plugins/{plugin_id}/{version}", dependencies=[Depends(auth)])
    def remove_plugin(plugin_id: str, version: str) -> dict:
        from mechscape.plugins.manager import PluginManager

        try:
            PluginManager().remove(plugin_id, version)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"removed": True}

    context.remove_plugin = remove_plugin

    @app.get("/projects/{key}/plugins", dependencies=[Depends(auth)])
    def project_plugins(key: str) -> dict:
        from mechscape.plugins.manager import PluginManager, sandbox_status
        from mechscape.plugins.builtin import builtin_catalog

        store = context.srv.get_store(_unkey(key))
        document = context.document_for(store)
        installed = builtin_catalog() + PluginManager().list_installed()
        identities = {f"{item['id']}@{item['version']}" for item in installed}
        return {
            "enabled": document.enabled_plugins,
            "dependencies": [item.model_dump() for item in document.plugin_dependencies],
            "missing": [
                item.model_dump()
                for item in document.plugin_dependencies
                if f"{item.id}@{item.version}" not in identities
            ],
            "sandbox": sandbox_status(),
        }

    context.project_plugins = project_plugins

    @app.put("/projects/{key}/plugins/{plugin_id}/{version}", dependencies=[Depends(auth)])
    def configure_project_plugin(key: str, plugin_id: str, version: str, body: dict) -> dict:
        from mechscape.plugins.manager import PluginManager

        context.writable(key)
        store = context.srv.get_store(_unkey(key))
        identity = f"{plugin_id}@{version}"
        enabled = body.get("enabled")
        if type(enabled) is not bool:
            raise HTTPException(422, "enabled must be a boolean")
        if enabled:
            try:
                plugin = PluginManager().describe(plugin_id, version)
            except (OSError, ValueError) as exc:
                raise HTTPException(404, "plugin version is not installed") from exc
            if not plugin["compatible"]:
                raise HTTPException(409, "plugin API version is incompatible")
            if not plugin["execution_available"]:
                raise HTTPException(409, plugin["health_reason"])
        document = context.document_for(store)
        document.enabled_plugins = [
            item for item in document.enabled_plugins if item.split("@", 1)[0] != plugin_id
        ]
        if enabled:
            document.enabled_plugins.append(identity)
        context.save_document(store, document)
        return {"enabled": document.enabled_plugins}

    context.configure_project_plugin = configure_project_plugin
