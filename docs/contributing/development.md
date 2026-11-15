# Development

Use Python 3.10–3.12 and install from the repository root:

```sh
python -m pip install -e '.[server,cli,dev,docs]'
python -m pytest
python tools/release_version.py --check
python tools/generate_contracts.py --check
```

For an uninstalled checkout, set `PYTHONPATH=src` when invoking Python tools.
Installed wheels never mutate import paths.

In `apps/desktop`, run `npm ci`, then `npm run dev`; start `mechscape serve`
separately for browser development. `npm run desktop:dev` starts Electron/Vite.
Choose a compatible Python interpreter through `MECHSCAPE_PYTHON`.

Validate with `npm run build` and `node --test tests/*.test.cjs`. Build the SDK
with `python -m build --wheel`, then a platform-local sidecar using
`python packaging/build_sidecar.py` and desktop using
`python packaging/build_desktop.py --dir`.
For the validated macOS Apple Silicon/Python 3.10 CPU environment,
apply `-c packaging/constraints/macos-arm64-py310.txt` when installing build
dependencies. This lock uses NumPy 2 and a compatible Arrow binary. Packaged
artifacts record the exact runtime they were built with separately; the local
legacy build environment also passes the scientific suite. Capture a platform's
validated runtime before updating its
constraints; Windows and Linux releases still need their own completed runs.

Build documentation with `python -m sphinx -W --keep-going -b html docs docs/_build/html`
and use `-b doctest` for executable documentation. Cross-platform CI checks CPU
execution, source boundaries, contract drift, and installed wheels outside the
checkout. Signed installers and notarization require release credentials.

Before distributing a desktop build, exercise its bundled service with
`python tools/verify_desktop.py --resources <app-resources-directory>`.
On macOS this directory is `MechScape.app/Contents/Resources`; on Windows it is
the packaged `resources` directory. The check creates a disposable synthetic
project, verifies SDK results through HTTP, tests annotations and every export
format, then restarts the service and restores an interrupted write. It retains
the fixture and a JSON report. Service credentials are generated in memory and
redacted from any retained failure log. Follow with native UI inspection on
each release platform; a service check does not verify Electron interactions.

Set `MECHSCAPE_TEST_DATA` for opt-in read-only real-data checks. Keep datasets,
generated projects, validation outputs, and apps outside Git. Public API changes
need docs, generated contracts, compatibility tests, and deprecation before
removal. Add behavior to shared services before exposing another adapter.
