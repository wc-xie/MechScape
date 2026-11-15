# Desktop plugins

MechScape accepts local `.mscape-plugin` archives through Settings > Plugins. A
package contains exactly `plugin.json` and one `py3-none-any.whl` wheel. The
manager checks archive paths, types, sizes, the declared wheel hash, manifest
schema, capability namespaces, and wheel purity before installing. It never
imports installed code into Electron or the Python sidecar.

The manifest declares an ID, display name, claimed publisher, semantic version,
host API minimum and maximum, supported platforms, wheel name and SHA-256,
capabilities (`importer`, `registration`, or `analysis`), permissions, and
resource limits. Each capability has a namespaced ID, input modalities,
parameter schema, and output schema. Installation is offline; wheels containing
native binaries, scripts, or entry points are rejected. Publisher text is not
an authenticated identity.

## Execution status

Third-party execution is **disabled** in this build. An ordinary child process
would not isolate an untrusted Python package from the user's files. The plugin
catalog reports the missing OS sandbox, and project activation is rejected.
Do not change `sandbox_status()` merely to make a package runnable. Release
requires a verified restricted XPC host on macOS and an AppContainer host on
Windows, with no network capability, brokered read-only inputs, bounded
resources, output validation, and containment tests on signed installers.

The bundled Multiplex IF, spatial transcriptomics, and SCiLS importers are reviewed
MechScape code, not third-party packages. IF links OME-TIFF sources without
copying full-resolution pixels and can use matching sibling metadata for
channel names and physical pixel size. Spatial transcriptomics imports sparse
10x counts and projection coordinates into a separate SpatialData table.
Unknown physical scale is preserved as source pixels; no physical-distance
cross-modal analysis is allowed until registration and calibration exist.
SCiLS imports paired coordinate/spectrum CSVs, validates zero-/one-based spot
indices, preserves exported normalization, and exposes m/z ion maps and
versioned point registration. See [SCiLS import](scils-import.md).

Portable snapshots include a dependency lock and imported data, never plugin
executables. Disabling or removing a package does not remove project data or
saved results.
