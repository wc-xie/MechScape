# Optional MechScape Napari integration

This directory preserves the existing `napari-mechscape` distribution and its
legacy `omics_io` and `util` namespaces. Install it independently with
`python -m pip install ./integrations/napari`.

The primary `mechscape` CPU SDK does not depend on Napari, Qt, or this integration.
Existing registry and coordinate conventions remain unchanged. The legacy Napari
plugin registry is separate from the desktop sandboxed-plugin protocol.
