"""
npe2 Reader Hook for OmicsLayer YAML files.

Wraps the OmicsRegistry auto-detection + loader system so that any
*_OmicsLayer.yaml can be dragged into napari or opened via File > Open.

Bridge to writers and widgets:
    Each returned layer's ``metadata`` dict carries:
        ``_omics_layer``    - the loaded SpatialOmicsLayer object
        ``_omics_yaml_path``- str path to the source YAML file

Writers use these to save back, and widget factories use them to build
the registration-plugin 'configs' list from viewer layers.
"""

from pathlib import Path
from typing import Callable, List, Optional, Union

# npe2 type aliases
LayerData = tuple  # (data, kwargs) | (data, kwargs, layer_type)
ReaderFunction = Callable[[Union[str, List[str]]], List[LayerData]]


def napari_get_reader(path: Union[str, List[str]]) -> Optional[ReaderFunction]:
    """
    npe2 reader hook — return a reader function if the path is a supported
    OmicsLayer YAML, otherwise return None to let napari try other plugins.

    Args:
        path: File path or list of paths passed by napari.

    Returns:
        Reader callable or None.
    """
    # npe2 may pass a list; only handle single files
    if isinstance(path, list):
        if len(path) != 1:
            return None
        path = path[0]

    p = Path(path)
    if p.suffix.lower() not in (".yaml", ".yml"):
        return None

    # Probe the file without loading data — detect_omics_type reads only the
    # YAML top-level keys, so this is fast and doesn't pull image data.
    try:
        from omics_io.plugins import get_omics_registry
        registry = get_omics_registry()
        omics_type = registry.detect_omics_type(p)
    except Exception:
        return None

    if omics_type is None:
        return None  # Not an OmicsLayer YAML — pass to next plugin

    return _reader_function


def _reader_function(path: Union[str, List[str]]) -> List[LayerData]:
    """
    Load an OmicsLayer YAML and return napari layer-data tuples.

    Embeds the SpatialOmicsLayer object in each layer's metadata so that
    the writer hook and widget factories can access it later.

    Args:
        path: YAML file path (string or single-element list).

    Returns:
        List of (data, kwargs, layer_type) tuples ready for napari.
    """
    if isinstance(path, list):
        path = path[0]
    path = Path(path)

    from omics_io.plugins import get_omics_registry
    registry = get_omics_registry()

    omics_layer = registry.load(path)
    layer_specs = omics_layer.to_napari_layers()

    result: List[LayerData] = []
    for item in layer_specs:
        data, kwargs, layer_type = item
        # Embed the omics layer reference for downstream use
        kwargs.setdefault("metadata", {})
        kwargs["metadata"]["_omics_layer"] = omics_layer
        kwargs["metadata"]["_omics_yaml_path"] = str(path)
        result.append((data, kwargs, layer_type))

    return result
