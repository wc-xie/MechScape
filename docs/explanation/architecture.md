# Shared engine and adapters

| Module | Owns | Forbidden dependencies |
|---|---|---|
| `models` | Units, coordinates, recipes, project/result contracts | Application, I/O, HTTP, GUI |
| `science` | Numerical calculations on supplied data | Project writes, application, HTTP, GUI |
| `io` | Readers, storage, migrations, exports, leases | SDK, application, HTTP, GUI |
| `application` | Project services, operations, workflows, jobs | SDK, HTTP, GUI |
| `sdk` | Supported Python facade | HTTP, GUI |
| `api`, `cli` | Transport and interaction adapters | Renderer internals |
| `_backends` | Reviewed existing scientific implementations | SDK, HTTP, GUI |

One distribution lives under `src/mechscape`; the desktop lives under
`apps/desktop`. Backends are packaged, never found through `sys.path` mutation.
Napari and its utilities remain a separate optional integration.

Application services coordinate writes and call numerical algorithms and I/O.
API routers retain existing behavior while delegating scientific work. A legacy
job adapter preserves stage routes; the new runtime provides shared durable
records and job-center compatibility without duplicating scientific calculations.

The renderer's `app` composes feature panels. Canvas geometry/tiled-image helpers,
annotation controllers, and registration viewport helpers have distinct owners.
The renderer uses typed transport contracts and cannot load Python code.

Project formats, identities, coordinate meanings, and scientific histories stay
compatible. Package releases, operation implementations, recipe engines, and data
schemas have independent versions. The package release source is
`src/mechscape/_version.py`; bumping it never changes a saved fitting engine.
Old import locations forward for at least one minor release.
