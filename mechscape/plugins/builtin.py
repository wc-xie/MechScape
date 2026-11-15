"""Bundled modality capabilities exposed through the desktop plugin catalog."""

from __future__ import annotations

from typing import Any


def builtin_catalog() -> list[dict[str, Any]]:
    common = {
        "publisher": "MechScape",
        "version": "1.0.0",
        "api_version": "1.0",
        "host_api_min": "1.0",
        "host_api_max": "1.0",
        "platforms": ["darwin-arm64", "win32-x64"],
        "permissions": ["selected_sources_read"],
        "package_sha256": "",
        "compatible": True,
        "execution_available": True,
        "health": "ready",
        "health_reason": "Bundled with MechScape",
        "built_in": True,
    }
    return [
        {
            **common,
            "id": "org.mechscape.multiplexif",
            "name": "Multiplex immunofluorescence",
            "capabilities": [{
                "id": "org.mechscape.multiplexif.import",
                "kind": "importer", "name": "OME-TIFF image import",
                "description": "Linked channels, image registration, and niche measurements",
                "input_modalities": ["multiplex_if"], "parameters": {}, "output": {},
            }],
        },
        {
            **common,
            "id": "org.mechscape.scils",
            "name": "SCiLS spatial metabolomics",
            "capabilities": [{
                "id": "org.mechscape.scils.import",
                "kind": "importer", "name": "SCiLS coordinate and spectrum CSV import",
                "description": "Spot-index validation, normalized spectra, ion maps, and registration",
                "input_modalities": ["spatial_metabolomics"], "parameters": {}, "output": {},
            }],
        },
        {
            **common,
            "id": "org.mechscape.spatialtranscriptomics",
            "name": "Spatial transcriptomics",
            "capabilities": [{
                "id": "org.mechscape.spatialtranscriptomics.import",
                "kind": "importer", "name": "10x matrix and projection import",
                "description": "Sparse counts, spot coordinates, and gene inspection",
                "input_modalities": ["spatial_transcriptomics"], "parameters": {}, "output": {},
            }],
        },
    ]
