"""
npe2 Writer Hook for OmicsLayer YAML files.

Retrieves the SpatialOmicsLayer stored in napari layer metadata by the
reader hook and delegates to the appropriate loader's ``save()`` method.

Deduplication: multiple napari layers produced from the same YAML all carry
the same SpatialOmicsLayer reference — the writer saves each source YAML
only once.
"""

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# npe2 type aliases
LayerData = Tuple[Any, Dict, str]
WriterFunction = Callable[[str, List[LayerData]], List[str]]


def napari_get_writer(
    path: str,
    layer_types: List[str],
) -> Optional[WriterFunction]:
    """
    npe2 writer hook — return a writer function for OmicsLayer YAML files.

    Args:
        path:        Output file path chosen by the user.
        layer_types: List of layer-type strings (e.g. ``["image", "points"]``).

    Returns:
        Writer callable or None.
    """
    if not path.lower().endswith((".yaml", ".yml")):
        return None

    return _writer_function


def _sync_niches_from_layer_data(layer_data_list: List[Any]) -> None:
    """
    Sync niche positions and deletions from the current napari Points layer data
    back into the live ``SpatialOmicsLayer`` objects before serialising.

    Requires that each Points layer was loaded with a ``features['niche_id']``
    column (added by every ``to_napari_layers()`` implementation).  Layers
    without that column are skipped safely.
    """
    import numpy as np

    seen_omics_ids: set = set()

    for item in layer_data_list:
        if not (isinstance(item, tuple) and len(item) == 3):
            continue
        data, meta_dict, layer_type = item
        if layer_type != "points" or not isinstance(meta_dict, dict):
            continue

        layer_meta = meta_dict.get("metadata") or {}
        omics_layer = layer_meta.get("_omics_layer")
        if omics_layer is None or not hasattr(omics_layer, "niches"):
            continue

        # One sync pass per unique omics_layer object (image layers share the same ref)
        obj_id = id(omics_layer)
        if obj_id in seen_omics_ids:
            continue
        seen_omics_ids.add(obj_id)

        # napari returns features as a pandas DataFrame in writer callbacks
        raw_features = meta_dict.get("features")
        if raw_features is None:
            continue
        try:
            # Works for both dict and pandas DataFrame
            niche_ids = list(raw_features["niche_id"])
        except (KeyError, TypeError):
            continue  # Layer was loaded without ID tracking — skip

        positions = np.asarray(data)
        if positions.ndim != 2 or len(positions) != len(niche_ids):
            continue  # Shape mismatch — skip to avoid corrupting data

        # Apply the layer's affine transform so layer-level moves (dragging
        # the whole layer) are captured, not just individual point moves.
        affine = meta_dict.get("affine")
        if affine is not None:
            affine = np.asarray(affine)
            if affine.shape == (3, 3):
                ones = np.ones((len(positions), 1))
                homogeneous = np.hstack([positions, ones])   # Nx3
                positions = (affine @ homogeneous.T).T[:, :2]  # Nx2

        # Map niche_id → new position from current napari state.
        # Napari Points data is in [row, col] = [y, x] order.
        # Niche.position is stored as [y, x], so store directly.
        id_to_pos = {}
        for i, nid in enumerate(niche_ids):
            id_to_pos[nid] = np.array([positions[i, 0], positions[i, 1]])  # [y, x]
        surviving_ids = set(niche_ids)

        new_niches = []
        for niche in omics_layer.niches:
            if niche.id in surviving_ids:
                niche.position = id_to_pos[niche.id]
                new_niches.append(niche)

        removed = len(omics_layer.niches) - len(new_niches)
        omics_layer.niches = new_niches

        if removed:
            print(f"[napari-mechscape] Removed {removed} deleted niche(s) from {type(omics_layer).__name__}")
        print(f"[napari-mechscape] Synced {len(new_niches)} niches from {type(omics_layer).__name__}")


def _sync_multiplexif_image_transforms(layer_data_list: List[Any]) -> None:
    """
    Sync image layer positions back into ``MultiplexIFLayer.image_translate``.

    In napari the user can shift a layer via the *translate* property OR via the
    *affine* panel — these are two separate transform components that compose
    additively.  We therefore capture::

        total_offset = layer.translate + affine_translation_column

    For OME-TIFF data several channel layers share the same ``MultiplexIFLayer``
    object.  We accumulate the **maximum-norm** offset seen across all of those
    channel layers so that moving any subset of them is captured correctly.

    Primary path: live ``napari.current_viewer()`` layers (GUI context).
    Fallback: ``layer_data_list`` kwargs (headless / unit-test context).
    """
    import numpy as np

    try:
        from omics_io.loaders.multiplexif_loader import MultiplexIFLayer
    except ImportError:
        return

    def _extract_transform(translate_arr, affine_obj) -> tuple:
        """Return (translate_2d, affine_3x3) as numpy arrays."""
        t = np.asarray(translate_arr, dtype=float).flatten()
        aff = np.asarray(affine_obj, dtype=float)
        return t, aff

    def _transform_norm(t_arr, aff_mat) -> float:
        """Scalar measure of how far the layer has moved from the origin."""
        t = np.asarray(t_arr, dtype=float).flatten()
        aff = np.asarray(aff_mat, dtype=float)
        # affine translation column + explicit translate
        if aff.ndim == 2 and aff.shape[0] >= 2:
            total = t + aff[:-1, -1]
        else:
            total = t
        return float(np.linalg.norm(total[-2:]))

    # candidates[id(omics_layer)] = (omics_layer, translate, affine_matrix, norm)
    candidates: dict = {}

    def _maybe_update(omics_layer, t_arr, aff_mat) -> None:
        norm = _transform_norm(t_arr, aff_mat)
        obj_id = id(omics_layer)
        if obj_id not in candidates or norm >= candidates[obj_id][3]:
            candidates[obj_id] = (omics_layer, t_arr, aff_mat, norm)

    # ---- Primary path: live viewer ----
    viewer_found_any = False
    try:
        import napari  # type: ignore
        viewer = napari.current_viewer()
        if viewer is not None:
            for layer in viewer.layers:
                meta = getattr(layer, "metadata", None) or {}
                omics_layer = meta.get("_omics_layer")
                if omics_layer is None or not isinstance(omics_layer, MultiplexIFLayer):
                    continue
                viewer_found_any = True
                t, aff = _extract_transform(layer.translate, np.asarray(layer.affine))
                _maybe_update(omics_layer, t, aff)
    except Exception as exc:
        print(f"[napari-mechscape] WARNING: viewer transform-sync failed: {exc}")

    # ---- Fallback: layer_data_list (headless / viewer unavailable) ----
    if not viewer_found_any:
        for item in layer_data_list:
            if not (isinstance(item, tuple) and len(item) == 3):
                continue
            _data, meta_dict, layer_type = item
            if layer_type != "image" or not isinstance(meta_dict, dict):
                continue
            layer_meta = meta_dict.get("metadata") or {}
            omics_layer = layer_meta.get("_omics_layer")
            if omics_layer is None or not isinstance(omics_layer, MultiplexIFLayer):
                continue
            t, aff = _extract_transform(
                meta_dict.get("translate", [0.0, 0.0]),
                meta_dict.get("affine", np.eye(3)),
            )
            _maybe_update(omics_layer, t, aff)

    # ---- Apply best transform to each unique omics_layer ----
    _IDENTITY = np.eye(3)
    for _obj_id, (omics_layer, t_arr, aff_mat, _norm) in candidates.items():
        omics_layer.image_translate = [float(t_arr[-2]), float(t_arr[-1])]
        if aff_mat.shape == (3, 3) and not np.allclose(aff_mat, _IDENTITY):
            omics_layer.image_affine = [[float(v) for v in row] for row in aff_mat]
        else:
            omics_layer.image_affine = None
        print(
            f"[napari-mechscape] Saved MultiplexIF transform — "
            f"translate={omics_layer.image_translate}, "
            f"affine={'identity' if omics_layer.image_affine is None else 'custom'}"
        )


def _writer_function(
    path: str,
    layer_data_list: List[Any],
) -> List[str]:
    """
    Save omics layer(s) back to YAML.

    Iterates the layer data list (npe2 ``LayerData`` tuples), extracts unique
    (omics_layer, yaml_path) pairs, and calls the appropriate loader's
    ``save()`` for each.

    Args:
        path:            Output path requested by napari's save dialog.
        layer_data_list: List of ``(data, meta_dict, layer_type)`` tuples.

    Returns:
        List of file paths that were written.
    """
    from omics_io.plugins import get_omics_registry
    registry = get_omics_registry()

    # Sync niche positions and deletions from napari state before serialising
    _sync_niches_from_layer_data(layer_data_list)
    # Sync MultiplexIF image layer translations (user drag-to-position)
    _sync_multiplexif_image_transforms(layer_data_list)

    written: List[str] = []
    seen: set = set()

    for item in layer_data_list:
        # npe2 LayerData: (data, meta_dict, layer_type_str)
        _data, meta_dict, _layer_type = item if isinstance(item, tuple) and len(item) == 3 else (None, {}, None)
        layer_meta = (meta_dict.get("metadata") or {}) if isinstance(meta_dict, dict) else {}
        omics_layer = layer_meta.get("_omics_layer")
        orig_path_str = layer_meta.get("_omics_yaml_path", "")

        if omics_layer is None:
            continue

        # Determine save path: prefer orig_path unless user provided a new one
        save_path = Path(path) if path else (Path(orig_path_str) if orig_path_str else None)
        if save_path is None:
            continue

        key = str(save_path)
        if key in seen:
            continue
        seen.add(key)

        try:
            # Detect omics type to get the right loader
            orig_path = Path(orig_path_str) if orig_path_str else save_path
            omics_type = registry.detect_omics_type(orig_path) if orig_path.exists() else None

            if omics_type:
                loader = registry.get_loader(omics_type)
                loader.save(omics_layer, save_path)
            else:
                # Fallback: call save_to_yaml directly on the layer
                omics_layer.save_to_yaml(save_path)

            written.append(key)
            print(f"[napari-mechscape] Saved to {save_path}")

        except Exception as e:
            print(f"[napari-mechscape] WARNING: Could not write {save_path}: {e}")

    return written
