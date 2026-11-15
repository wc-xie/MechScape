# MechScape

A local-first scientific desktop and Python SDK for spatial mechanomics and
multimodal tissue analysis. The desktop, SDK, CLI, and local HTTP API share one
scientific engine and compatible projects.

## Python SDK

Use Python 3.10–3.12. From this repository:

```sh
python -m pip install .
# Development with the local service, CLI, and documentation tools:
python -m pip install -e '.[server,cli,dev,docs]'
```

```python
from mechscape import Project, Pipeline

with Project.open("samples/Kidney") as project:
    print(project.summary)
    print(project.query(limit=100)["total"])
```

Projects open read-only by default. Use `mode="r+"` to import data or save results.
Build pipelines from registered operation IDs; explicitly register trusted Python
functions for custom analysis. Saved recipes and snapshots never carry code.

Run the complete synthetic example with `python examples/sdk_workflow.py`.
See [SDK tutorial](docs/tutorials/sdk-workflow.md),
[custom analysis](docs/tutorials/custom-analysis.md), and
[architecture](docs/explanation/architecture.md).

## Desktop development and packaging

```sh
mechscape serve
# In another terminal:
cd apps/desktop
npm ci
npm run desktop:dev
```

The desktop launcher can start its own sidecar. Set `MECHSCAPE_PYTHON` to choose
an installed development interpreter. For browser-only development use `npm run dev`
with the service started separately.

Build the renderer with `npm run build`, then from the repository root:

```sh
python packaging/build_sidecar.py
python packaging/build_desktop.py --dir
```

Distribution signing and notarization require platform release credentials.
The optional Napari integration is installed separately from `integrations/napari`.

## Verification and documentation

```sh
python -m pytest
python tools/generate_contracts.py --check
python tools/release_version.py --check
python -m build --wheel
python tools/verify_wheel.py
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

Python lives under `src/mechscape`, desktop features under `apps/desktop`, and
shared scientific and contract tests under `tests`. Documentation includes
runnable examples, API reference, workflow guides, and architecture decisions.
Raw datasets and build/validation outputs are excluded from Git.
