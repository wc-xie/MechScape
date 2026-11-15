# Operation and transport contracts

Inspect `project.operations.list()` or the authenticated `/capabilities` endpoint
for operation versions, parameter schemas, named ports, and preview support.
Core families are `project.import`, `mechanomics.*`, `spatial.*`, `analysis.*`,
`project.groups.*`, `project.annotations.*`, `project.cohorts.*`, and exports.
Legacy stage and analysis names resolve through aliases.

Typed HTTP `/projects/{key}/runs`, `/operations`, and `/pipelines` adapters use the
same runtime. Jobs appear in the existing desktop job center and authenticated
WebSocket stream. HTTP never exposes callable registration.

The generated [OpenAPI document](openapi.json) includes serialized public model
contracts under `Public*` names. Those schemas include default values; HTTP
request schemas retain the server's actual optional fields. Renderer transport
aliases are generated; UI drafts can intentionally be partial.

```sh
PYTHONPATH=src python tools/generate_contracts.py
PYTHONPATH=src python tools/generate_contracts.py --check
```
