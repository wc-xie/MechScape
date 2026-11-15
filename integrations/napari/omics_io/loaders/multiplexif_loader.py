"""
Multiplex Immunofluorescence (IF) Loader Plugin

Loads and saves Multiplex IF whole-slide image data (Aperio SVS, OME-TIFF,
Vectra/Polaris QPTIFF, and compatible formats) with proper coordinate management.

Native coordinate space: PIXEL (image pixels)
Physical scale: micrometers per pixel (MPP), read from image metadata
"""

from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Optional, Tuple
import yaml
import numpy as np

from ..base import (
    SpatialOmicsLayer,
    OmicsMetadata,
    Channel,
    Niche,
    ReferenceImage,
)
from ..coordinates import CoordinateSpace, CoordinateFactory
from ..plugins import OmicsLoaderPlugin


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_color: str) -> Tuple[float, float, float]:
    """Convert ``#RRGGBB`` hex string to normalised (r, g, b) floats in [0, 1]."""
    c = hex_color.lstrip('#')
    if len(c) == 3:
        c = ''.join(ch * 2 for ch in c)
    if len(c) < 6:
        return (1.0, 1.0, 1.0)
    r = int(c[0:2], 16) / 255.0
    g = int(c[2:4], 16) / 255.0
    b = int(c[4:6], 16) / 255.0
    return (r, g, b)


_COLORMAP_MAP = {
    # dominant-color → napari colormap name
    'red':     'red',
    'green':   'green',
    'blue':    'blue',
    'cyan':    'cyan',
    'magenta': 'magenta',
    'yellow':  'yellow',
}

# Cycle of colormaps used when channel colour is white/black/unknown
_FALLBACK_COLORMAPS = ['cyan', 'magenta', 'yellow', 'green', 'red', 'blue']


def _hex_to_napari_colormap(hex_color: str) -> str:
    """Map a ``#RRGGBB`` colour to the nearest napari colormap name."""
    r, g, b = _hex_to_rgb(hex_color)
    dominant = max(('red', r), ('green', g), ('blue', b), key=lambda t: t[1])
    dominant_name, dominant_val = dominant
    # Only use color if it clearly dominates (avoid mapping near-white to 'green')
    if dominant_val < 0.3:
        return 'gray'
    # Near-white or near-gray: all channels similar
    if abs(r - g) < 0.15 and abs(g - b) < 0.15:
        return 'gray'
    # Mixed channels
    if r > 0.5 and g > 0.5 and b < 0.3:
        return 'yellow'
    if r > 0.5 and b > 0.5 and g < 0.3:
        return 'magenta'
    if g > 0.5 and b > 0.5 and r < 0.3:
        return 'cyan'
    return _COLORMAP_MAP.get(dominant_name, 'gray')


class MultiplexIFLayer(SpatialOmicsLayer):
    """
    Multiplex Immunofluorescence whole-slide image data layer.

    Native coordinate space is PIXEL (image pixels from the scanner).
    Physical positions are obtained by multiplying pixel coordinates by the
    instrument's MPP (micrometers-per-pixel) value.

    Each niche represents one tissue section (one SVS, OME-TIFF, or QPTIFF file).
    Fluorescence channel definitions include biomarker labels, pseudo-colors,
    and acquisition parameters.
    """

    def __init__(self):
        super().__init__(
            metadata=OmicsMetadata(
                version="1.0",
                description="",
                sample_id="",
                created_at=datetime.now(),
                modified_at=datetime.now(),
                metadata={},
            ),
            coordinate_space=CoordinateSpace.PIXEL,
            unit="um",
        )
        # MPP (micrometers per pixel) – the primary spatial calibration value
        self.mpp: float = 1.0
        # Cache of the reference_image section from the YAML (used for save)
        self.reference_image_meta: Dict[str, Any] = {}
        # Full instrument / scan metadata from the YAML
        self.instrument_metadata: Dict[str, Any] = {}
        self.scan_info: Dict[str, Any] = {}
        # Path to an OME-TIFF file for per-channel loading in to_napari_layers()
        self._ome_tiff_path: Optional[Path] = None
        # Path to a QPTIFF file for per-channel loading in to_napari_layers()
        self._qptiff_path: Optional[Path] = None
        # User-set image translate in physical (µm) units [y, x], persisted to YAML
        self.image_translate: List[float] = [0.0, 0.0]
        # Full affine matrix from napari (3×3 for 2-D), None = identity
        self.image_affine: Optional[List[List[float]]] = None

    # ==================== Loading ====================

    def load_from_yaml(self, yaml_path: Path) -> None:
        """
        Load Multiplex IF data from a YAML configuration file.

        Args:
            yaml_path: Path to the OmicsLayer YAML file
        """
        yaml_path = Path(yaml_path)
        base_path = yaml_path.parent

        with open(yaml_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)

        if_config = config.get("MultiplexIF", {})

        # ---- Metadata ----
        self.metadata.version = str(if_config.get("version", "1.0"))
        self.metadata.description = if_config.get("description", "")
        self.metadata.sample_id = yaml_path.stem
        self.metadata.metadata = {"source_file": str(yaml_path)}

        # ---- Calibration (MPP) ----
        ref_meta = if_config.get("reference_image", {})
        self.reference_image_meta = ref_meta
        calib = ref_meta.get("calibration", {})
        raw_mpp = calib.get("mpp", calib.get("pixel_to_um_ratio", 1.0))
        self.mpp = float(raw_mpp) if isinstance(raw_mpp, (int, float)) else 1.0

        # ---- Saved image transform (translate + optional affine) ----
        saved_transform = ref_meta.get("transform", {})
        raw_t = saved_transform.get("translate", [0.0, 0.0])
        try:
            self.image_translate = [float(raw_t[0]), float(raw_t[1])]
        except (TypeError, IndexError, ValueError):
            self.image_translate = [0.0, 0.0]
        import numpy as _np
        raw_aff = saved_transform.get("affine")
        if raw_aff is not None:
            try:
                aff = _np.asarray(raw_aff, dtype=float)
                if aff.shape == (3, 3):
                    self.image_affine = aff.tolist()
                else:
                    self.image_affine = None
            except Exception:
                self.image_affine = None
        else:
            self.image_affine = None

        # ---- Extended metadata for later save ----
        raw_meta = if_config.get("metadata", {})
        self.instrument_metadata = raw_meta.get("instrument", {})
        self.scan_info = raw_meta.get("scan_info", {})

        # ---- Coordinate system (PIXEL -> WORLD using MPP) ----
        self.coordinate_system = CoordinateFactory.from_multiplexif_yaml(if_config)

        # ---- Channels ----
        for ch_config in if_config.get("channels", []):
            self.add_channel(Channel.from_dict(ch_config))

        # ---- Reference image (thumbnail from image file) ----
        img_relative = ref_meta.get("relative_image_path", "")
        img_fmt = ref_meta.get("format", "").upper()
        if img_relative:
            img_path = base_path / img_relative
            if img_path.exists():
                is_qptiff = (img_fmt == "QPTIFF" or
                             img_relative.lower().endswith('.qptiff'))
                is_ome = (img_fmt == "OME-TIFF" or
                          img_relative.lower().endswith(('.ome.tiff', '.ome.tif')))
                if is_qptiff:
                    ref_img = self._load_qptiff_thumbnail(img_path)
                    self._qptiff_path = img_path
                elif is_ome:
                    ref_img = self._load_ome_tiff_thumbnail(img_path)
                    self._ome_tiff_path = img_path
                else:
                    ref_img = self._load_svs_thumbnail(img_path)
                if ref_img is not None:
                    self.add_reference_image(ref_img)
            else:
                print(f"  [INFO] Image file not found at: {img_path}")

        # ---- Niches (one per tissue section / SVS file) ----
        for niche_config in if_config.get("niches", []):
            self.add_niche(Niche.from_dict(niche_config))

        print(
            f"  Loaded {len(self.niches)} niche(s), "
            f"{len(self.channels)} channel(s), "
            f"MPP={self.mpp} um/px"
        )

    def _load_svs_thumbnail(self, svs_path: Path) -> Optional[ReferenceImage]:
        """
        Load a display-ready thumbnail from an SVS whole-slide image.

        Tries providers in order: openslide → tifffile pyramid → PIL.
        Returns a ReferenceImage whose calibration carries the effective
        pixel-to-um ratio (mpp × downsample_factor) so that the thumbnail
        can be displayed at correct physical scale in Napari.

        Args:
            svs_path: Path to the SVS file

        Returns:
            ReferenceImage or None if loading failed
        """
        MAX_DIM = 2048  # Maximum thumbnail dimension (pixels)

        # ---- 1. openslide (handles SVS natively with proper level selection) ----
        try:
            import openslide  # type: ignore
            slide = openslide.OpenSlide(str(svs_path))
            w_full, h_full = slide.dimensions
            scale = min(MAX_DIM / w_full, MAX_DIM / h_full, 1.0)
            thumb = slide.get_thumbnail((int(w_full * scale), int(h_full * scale)))
            img_data = np.array(thumb.convert("RGB"))
            slide.close()
            ds_factor = 1.0 / scale
            print(f"  Loaded SVS thumbnail via openslide ({img_data.shape[1]}×{img_data.shape[0]})")
            return self._make_reference_image(svs_path, img_data, ds_factor)
        except ImportError:
            pass
        except Exception as e:
            print(f"  [WARNING] openslide failed: {e}")

        # ---- 2. tifffile – walk pyramid pages, pick smallest level ≥ 128 px ----
        try:
            import tifffile  # type: ignore
            with tifffile.TiffFile(str(svs_path)) as tif:
                full_h = tif.pages[0].shape[0]
                best_page = None
                best_h = None

                for page in tif.pages:
                    if len(page.shape) < 2:
                        continue
                    h, w = page.shape[:2]
                    # Ignore pages that are too small (label/barcode ~50px) or
                    # too large (> MAX_DIM).  Keep the page closest to MAX_DIM.
                    if h < 128 or w < 128:
                        continue
                    if max(h, w) <= MAX_DIM:
                        if best_h is None or h > best_h:
                            best_page = page
                            best_h = h
                        break  # Pages are ordered largest→smallest; first fit wins

                if best_page is None:
                    # Fallback: use the smallest page ≥ 128 px
                    for page in reversed(tif.pages):
                        h, w = page.shape[:2]
                        if h >= 128 and w >= 128:
                            best_page = page
                            best_h = h
                            break

                if best_page is not None:
                    img_data = best_page.asarray()
                    if img_data.ndim == 2:
                        img_data = np.stack([img_data] * 3, axis=-1)
                    ds_factor = full_h / best_h
                    print(
                        f"  Loaded SVS thumbnail via tifffile "
                        f"({img_data.shape[1]}×{img_data.shape[0]}, "
                        f"ds={ds_factor:.1f}x)"
                    )
                    return self._make_reference_image(svs_path, img_data, ds_factor)

        except ImportError:
            pass
        except Exception as e:
            print(f"  [WARNING] tifffile thumbnail failed: {e}")

        # ---- 3. PIL – read whole image and create thumbnail ----
        try:
            from PIL import Image  # type: ignore
            img = Image.open(str(svs_path))
            img.thumbnail((MAX_DIM, MAX_DIM), Image.LANCZOS)
            img_data = np.array(img.convert("RGB"))
            w_full = img.size[0] / (img_data.shape[1] / img.size[0])
            ds_factor = w_full / img_data.shape[1]
            print(f"  Loaded SVS thumbnail via PIL ({img_data.shape[1]}×{img_data.shape[0]})")
            return self._make_reference_image(svs_path, img_data, ds_factor)
        except Exception as e:
            print(f"  [WARNING] PIL thumbnail failed: {e}")

        print(f"  [INFO] Could not load thumbnail from {svs_path.name}; image layer skipped.")
        return None

    def _load_ome_tiff_thumbnail(self, ome_path: Path) -> Optional[ReferenceImage]:
        """
        Load a display-ready composite thumbnail from an OME-TIFF file.

        Reads the smallest pyramid level available (or downsamples the full
        image), then builds an RGB preview via a max-intensity projection
        across channels coloured roughly by their stored pseudo-colour.

        Args:
            ome_path: Path to the OME-TIFF file

        Returns:
            ReferenceImage or None if loading failed
        """
        MAX_DIM = 2048

        try:
            import tifffile  # type: ignore
        except ImportError:
            print("  [WARNING] tifffile not installed – cannot load OME-TIFF thumbnail.")
            return None

        try:
            with tifffile.TiffFile(str(ome_path)) as tif:
                if not tif.series:
                    return None

                series = tif.series[0]
                full_shape = series.shape  # e.g. (C, Y, X) or (T, Z, C, Y, X)
                axes = series.axes.upper()

                # --- Choose the smallest sub-resolution level that is still large enough ---
                level_to_use = 0
                if hasattr(series, 'levels') and len(series.levels) > 1:
                    for lvl_idx, lvl in enumerate(series.levels):
                        lvl_shape = lvl.shape
                        h = lvl_shape[axes.index('Y')] if 'Y' in axes else lvl_shape[-2]
                        w = lvl_shape[axes.index('X')] if 'X' in axes else lvl_shape[-1]
                        if max(h, w) <= MAX_DIM and h >= 128 and w >= 128:
                            level_to_use = lvl_idx
                            break
                    data = tif.series[0].levels[level_to_use].asarray()
                    level_axes = series.levels[level_to_use].axes.upper()
                else:
                    data = series.asarray()
                    level_axes = axes

                # --- Normalise to (C, Y, X) ---
                # Move C to axis 0 if present
                if 'C' in level_axes:
                    c_ax = level_axes.index('C')
                    data = np.moveaxis(data, c_ax, 0)
                    level_axes = 'C' + level_axes.replace('C', '')
                else:
                    data = data[np.newaxis]   # treat as single channel
                    level_axes = 'C' + level_axes

                # Collapse any remaining non-YX axes (Z, T, …) by taking index 0
                while data.ndim > 3:
                    data = data[:, 0]

                # data shape is now (C, H, W)
                n_ch, h, w = data.shape

                # --- Downsample if still too large ---
                ds_factor = 1.0
                if max(h, w) > MAX_DIM:
                    scale = MAX_DIM / max(h, w)
                    new_h, new_w = int(h * scale), int(w * scale)
                    try:
                        from PIL import Image as PilImage  # type: ignore
                        resized = []
                        for ch_idx in range(n_ch):
                            ch_8 = (data[ch_idx].astype(np.float32) / max(
                                data[ch_idx].max(), 1) * 255).astype(np.uint8)
                            pil_ch = PilImage.fromarray(ch_8).resize(
                                (new_w, new_h), PilImage.LANCZOS)
                            resized.append(np.array(pil_ch))
                        data = np.stack(resized, axis=0)
                        ds_factor = h / new_h
                        h, w = new_h, new_w
                    except ImportError:
                        # Simple strided downsample
                        step = int(np.ceil(max(h, w) / MAX_DIM))
                        data = data[:, ::step, ::step]
                        ds_factor = float(step)
                        h, w = data.shape[1], data.shape[2]

                # --- Build RGB composite ---
                # Assign each channel a colour from the loaded channel list
                channel_list = list(self.channels.values())
                rgb_acc = np.zeros((h, w, 3), dtype=np.float64)
                for i in range(n_ch):
                    ch_data = data[i].astype(np.float64)
                    ch_max = ch_data.max()
                    if ch_max == 0:
                        continue
                    ch_norm = ch_data / ch_max
                    # Get pseudo-colour for this channel
                    if i < len(channel_list):
                        hex_col = channel_list[i].metadata.get('pseudo_color', '#FFFFFF')
                    else:
                        hex_col = '#FFFFFF'
                    r, g, b = _hex_to_rgb(hex_col)
                    rgb_acc[:, :, 0] += ch_norm * r
                    rgb_acc[:, :, 1] += ch_norm * g
                    rgb_acc[:, :, 2] += ch_norm * b

                # Clip and convert to uint8
                rgb_max = rgb_acc.max()
                if rgb_max > 0:
                    rgb_acc = rgb_acc / rgb_max
                img_data = (rgb_acc * 255).clip(0, 255).astype(np.uint8)

            print(
                f"  Loaded OME-TIFF thumbnail via tifffile "
                f"({w}×{h}, {n_ch} ch, ds={ds_factor:.1f}x)"
            )
            return self._make_reference_image(ome_path, img_data, ds_factor)

        except Exception as e:
            print(f"  [WARNING] OME-TIFF thumbnail failed: {e}")
            return None

    def _load_qptiff_thumbnail(self, qptiff_path: Path) -> Optional[ReferenceImage]:
        """
        Load a display-ready composite thumbnail from a QPTIFF file.

        QPTIFF files (Vectra/Polaris) store full-resolution and reduced-resolution
        pages per channel, plus thumbnail and overview pages.  This method builds
        an RGB composite from the smallest usable reduced-resolution level.

        Args:
            qptiff_path: Path to the QPTIFF file

        Returns:
            ReferenceImage or None if loading failed
        """
        MAX_DIM = 2048

        try:
            import tifffile  # type: ignore
        except ImportError:
            print("  [WARNING] tifffile not installed – cannot load QPTIFF thumbnail.")
            return None

        try:
            import xml.etree.ElementTree as _ET

            with tifffile.TiffFile(str(qptiff_path)) as tif:
                # Collect full-resolution and reduced-resolution pages by channel
                full_res_pages = []
                reduced_levels: Dict[int, list] = {}  # page_h -> list of pages

                for page in tif.pages:
                    desc_tag = page.tags.get('ImageDescription')
                    if not desc_tag:
                        continue
                    try:
                        root = _ET.fromstring(desc_tag.value)
                    except _ET.ParseError:
                        continue

                    img_type = root.findtext('ImageType', '')
                    if img_type == 'FullResolution':
                        full_res_pages.append(page)
                    elif img_type == 'ReducedResolution':
                        h = page.shape[0] if len(page.shape) >= 2 else 0
                        reduced_levels.setdefault(h, []).append(page)

                if not full_res_pages:
                    return None

                full_h = full_res_pages[0].shape[0]
                n_ch = len(full_res_pages)

                # Pick the smallest reduced level that is >= 128 px and <= MAX_DIM
                best_pages = None
                best_h = None
                for h in sorted(reduced_levels.keys()):
                    pages = reduced_levels[h]
                    if len(pages) == n_ch and 128 <= h <= MAX_DIM:
                        best_pages = pages
                        best_h = h

                # If no reduced level fits, try full-res pages (may be large)
                if best_pages is None:
                    # Try the largest reduced level that has the right channel count
                    for h in sorted(reduced_levels.keys(), reverse=True):
                        pages = reduced_levels[h]
                        if len(pages) == n_ch and h >= 128:
                            best_pages = pages
                            best_h = h
                            break

                if best_pages is None:
                    best_pages = full_res_pages
                    best_h = full_h

                ds_factor = full_h / best_h

                # Read all channel data
                channel_data = []
                for page in best_pages:
                    channel_data.append(page.asarray())

                h, w = channel_data[0].shape[:2]

                # If still too large, stride-downsample
                if max(h, w) > MAX_DIM:
                    step = int(np.ceil(max(h, w) / MAX_DIM))
                    channel_data = [ch[::step, ::step] for ch in channel_data]
                    ds_factor *= float(step)
                    h, w = channel_data[0].shape[:2]

                # Build RGB composite using channel pseudo-colours
                channel_list = list(self.channels.values())
                rgb_acc = np.zeros((h, w, 3), dtype=np.float64)
                for i, ch_data in enumerate(channel_data):
                    ch_f = ch_data.astype(np.float64)
                    ch_max = ch_f.max()
                    if ch_max == 0:
                        continue
                    ch_norm = ch_f / ch_max
                    if i < len(channel_list):
                        hex_col = channel_list[i].metadata.get('pseudo_color', '#FFFFFF')
                    else:
                        hex_col = '#FFFFFF'
                    r, g, b = _hex_to_rgb(hex_col)
                    rgb_acc[:, :, 0] += ch_norm * r
                    rgb_acc[:, :, 1] += ch_norm * g
                    rgb_acc[:, :, 2] += ch_norm * b

                rgb_max = rgb_acc.max()
                if rgb_max > 0:
                    rgb_acc = rgb_acc / rgb_max
                img_data = (rgb_acc * 255).clip(0, 255).astype(np.uint8)

            print(
                f"  Loaded QPTIFF thumbnail via tifffile "
                f"({w}×{h}, {n_ch} ch, ds={ds_factor:.1f}x)"
            )
            return self._make_reference_image(qptiff_path, img_data, ds_factor)

        except Exception as e:
            print(f"  [WARNING] QPTIFF thumbnail failed: {e}")
            return None

    def _make_reference_image(
        self,
        svs_path: Path,
        img_data: np.ndarray,
        ds_factor: float,
    ) -> ReferenceImage:
        """Build a ReferenceImage from thumbnail data and downsample factor."""
        effective_pixel_um = self.mpp * ds_factor
        calibration = {
            "pixel_to_um_ratio": effective_pixel_um,
            "mpp": self.mpp,
            "downsample_factor": ds_factor,
        }
        return ReferenceImage(
            data=img_data,
            path=svs_path,
            calibration=calibration,
            metadata=self.reference_image_meta,
        )

    # ==================== Saving ====================

    def save_to_yaml(self, yaml_path: Path) -> None:
        """
        Save Multiplex IF layer configuration to YAML.

        Re-serialises channel and niche data; preserves reference_image and
        metadata sections that were loaded from the original file.

        Args:
            yaml_path: Output path for YAML file
        """
        yaml_path = Path(yaml_path)

        # Channels: round-trip all fields (standard + extra in metadata)
        channels_out = []
        for ch in self.channels.values():
            ch_dict = {"name": ch.name, "type": ch.type}
            ch_dict.update(ch.metadata)  # biomarker, pseudo_color, filter, etc.
            channels_out.append(ch_dict)

        # Build reference_image dict: merge cached metadata with current transform
        import numpy as _np
        _IDENTITY_3x3 = _np.eye(3)
        ref_image_out = dict(self.reference_image_meta)
        existing_transform = dict(ref_image_out.get("transform", {}))
        existing_transform["translate"] = [float(v) for v in self.image_translate]
        if self.image_affine is not None:
            aff = _np.asarray(self.image_affine, dtype=float)
            if not _np.allclose(aff, _IDENTITY_3x3):
                existing_transform["affine"] = [[float(v) for v in row] for row in aff]
            else:
                existing_transform.pop("affine", None)
        else:
            existing_transform.pop("affine", None)
        ref_image_out["transform"] = existing_transform

        config = {
            "MultiplexIF": {
                "version": self.metadata.version,
                "description": self.metadata.description,
                "channels": channels_out,
                "reference_image": ref_image_out,
                "niches_properties": {
                    "relative_niches_path": "./",
                    "physical_scale": "um",
                    "origin": "top-left",
                },
                "niches": [niche.to_dict() for niche in self.niches],
                "metadata": {
                    "sample_id": self.metadata.sample_id,
                    "timestamp": datetime.now().isoformat(),
                    "instrument": self.instrument_metadata,
                    "scan_info": self.scan_info,
                    "n_channels": len(self.channels),
                },
            }
        }

        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False, width=1000)

        print(f"Saved Multiplex IF layer to {yaml_path}")

    # ==================== Napari representation ====================

    def to_napari_layers(self) -> List[Tuple[Any, Dict[str, Any], str]]:
        """
        Convert this layer to a list of Napari layer specifications.

        For SVS sources: returns one RGB thumbnail image layer.
        For OME-TIFF sources: returns one grayscale image layer per channel
        (plus a composite thumbnail if a reference image is already loaded),
        matching the standard multi-channel display used by napari.

        Returns:
            List of (data, kwargs, layer_type) tuples
        """
        layers = []

        # ---- QPTIFF: load per-channel image layers ----
        if self._qptiff_path is not None and self._qptiff_path.exists():
            qptiff_layers = self._qptiff_channel_layers()
            if qptiff_layers:
                layers.extend(qptiff_layers)
            else:
                layers.extend(self._reference_image_layers())
        # ---- OME-TIFF: load per-channel image layers ----
        elif self._ome_tiff_path is not None and self._ome_tiff_path.exists():
            ome_layers = self._ome_tiff_channel_layers()
            if ome_layers:
                layers.extend(ome_layers)
                # Skip composite thumbnail when full channel data is available
                # so napari doesn't show a redundant blended RGB on top.
                pass
            else:
                # Fallback: display the composite thumbnail as usual
                layers.extend(self._reference_image_layers())
        else:
            # ---- SVS / generic: composite thumbnail image layer ----
            layers.extend(self._reference_image_layers())

        # ---- Niche points (tissue section positions in world/physical space) ----
        if self.niches:
            # Transform pixel positions to world space (scale by MPP)
            try:
                positions = self.get_positions(CoordinateSpace.WORLD)
            except Exception:
                positions = self.get_niche_positions()

            # Use the full-image area to set a meaningful point size
            # Default to width of tissue in um (capped for usability)
            point_size = 200.0
            if self.niches[0].area:
                w = self.niches[0].area.get("width", "unknown")
                if isinstance(w, (int, float)):
                    point_size = max(100.0, float(w) * 0.05)

            layers.append((
                positions,
                {
                    "name": "Tissue Section",
                    "face_color": "magenta",
                    "border_color": "white",
                    "size": point_size,
                    "border_width": 0.1,
                    "opacity": 0.7,
                },
                "points",
            ))

        return layers

    # ---- internal helpers ----

    def _reference_image_layers(self) -> List[Tuple[Any, Dict[str, Any], str]]:
        """Return napari image layers for the composite / thumbnail reference images."""
        layers = []
        for i, ref_img in enumerate(self.reference_images):
            pixel_um = ref_img.calibration.get("pixel_to_um_ratio", self.mpp)
            name = "MultiplexIF Reference"
            if len(self.reference_images) > 1:
                name += f" {i + 1}"
            kwargs: Dict[str, Any] = {
                "name": name,
                "scale": [pixel_um, pixel_um],
                "translate": list(self.image_translate),
                "opacity": 1.0,
                "colormap": "gray",
                "blending": "translucent",
                "gamma": 0.8,
            }
            if self.image_affine is not None:
                kwargs["affine"] = self.image_affine
            layers.append((ref_img.data, kwargs, "image"))
        return layers

    def _ome_tiff_channel_layers(self) -> List[Tuple[Any, Dict[str, Any], str]]:
        """
        Load each channel from the OME-TIFF file and return one napari image
        layer per channel, scaled to physical (µm) coordinates.

        Downsamples to at most 4096 px on the long axis to keep memory usage
        manageable for large slides.

        Returns:
            List of (data, kwargs, layer_type) tuples, one per channel.
            Returns an empty list if loading fails.
        """
        MAX_DIM = 4096

        try:
            import tifffile  # type: ignore
        except ImportError:
            print("  [WARNING] tifffile not installed – cannot load OME-TIFF channels.")
            return []

        layers: List[Tuple[Any, Dict[str, Any], str]] = []
        channel_list = list(self.channels.values())

        try:
            with tifffile.TiffFile(str(self._ome_tiff_path)) as tif:
                if not tif.series:
                    return []

                series = tif.series[0]
                axes = series.axes.upper()
                data = series.asarray()

                # Normalise to (C, Y, X)
                if 'C' in axes:
                    c_ax = axes.index('C')
                    data = np.moveaxis(data, c_ax, 0)
                    axes = 'C' + axes.replace('C', '')
                else:
                    data = data[np.newaxis]

                # Collapse Z/T by taking first index
                while data.ndim > 3:
                    data = data[:, 0]

                n_ch, h, w = data.shape

                # Downsample if needed
                ds_factor = 1.0
                if max(h, w) > MAX_DIM:
                    step = int(np.ceil(max(h, w) / MAX_DIM))
                    data = data[:, ::step, ::step]
                    ds_factor = float(step)
                    h, w = data.shape[1], data.shape[2]

            # Build one napari layer per channel
            effective_pixel_um = self.mpp * ds_factor
            for ch_idx in range(n_ch):
                ch_data = data[ch_idx]

                if ch_idx < len(channel_list):
                    ch_obj = channel_list[ch_idx]
                    ch_name = ch_obj.metadata.get('biomarker', ch_obj.name)
                    pseudo_color = ch_obj.metadata.get('pseudo_color', '#FFFFFF')
                else:
                    ch_name = f"CH{ch_idx + 1}"
                    pseudo_color = '#FFFFFF'

                colormap = _hex_to_napari_colormap(pseudo_color)
                if colormap == 'gray':
                    # Use cycling fallback so channels are visually distinct
                    colormap = _FALLBACK_COLORMAPS[ch_idx % len(_FALLBACK_COLORMAPS)]

                ch_kwargs: Dict[str, Any] = {
                    "name": ch_name,
                    "scale": [effective_pixel_um, effective_pixel_um],
                    "translate": list(self.image_translate),
                    "opacity": 0.8,
                    "colormap": colormap,
                    "blending": "additive",
                    "visible": True,
                }
                if self.image_affine is not None:
                    ch_kwargs["affine"] = self.image_affine
                layers.append((ch_data, ch_kwargs, "image"))

            print(
                f"  Loaded {n_ch} OME-TIFF channel(s) "
                f"({w}×{h} px, scale={effective_pixel_um:.3f} µm/px)"
            )
        except Exception as e:
            print(f"  [WARNING] OME-TIFF channel loading failed: {e}")
            return []

        return layers

    def _qptiff_channel_layers(self) -> List[Tuple[Any, Dict[str, Any], str]]:
        """
        Load each channel from the QPTIFF file and return one napari image
        layer per channel, scaled to physical (µm) coordinates.

        QPTIFF stores each channel as separate TIFF pages.  Full-resolution
        pages are identified by ``<ImageType>FullResolution</ImageType>`` in
        their XML description.  The best pyramid level is selected based on
        a memory budget (default ~500 MB total across all channels) to
        balance image quality against memory usage.

        Returns:
            List of (data, kwargs, layer_type) tuples, one per channel.
            Returns an empty list if loading fails.
        """
        # Memory budget in bytes for all channels combined (~500 MB)
        MAX_MEMORY_BYTES = 500 * 1024 * 1024

        try:
            import tifffile  # type: ignore
            import xml.etree.ElementTree as _ET
        except ImportError:
            print("  [WARNING] tifffile not installed – cannot load QPTIFF channels.")
            return []

        layers: List[Tuple[Any, Dict[str, Any], str]] = []
        channel_list = list(self.channels.values())

        try:
            with tifffile.TiffFile(str(self._qptiff_path)) as tif:
                # Collect full-resolution and reduced-resolution pages
                full_res_pages = []
                reduced_levels: Dict[int, list] = {}

                for page in tif.pages:
                    desc_tag = page.tags.get('ImageDescription')
                    if not desc_tag:
                        continue
                    try:
                        root = _ET.fromstring(desc_tag.value)
                    except _ET.ParseError:
                        continue

                    img_type = root.findtext('ImageType', '')
                    if img_type == 'FullResolution':
                        full_res_pages.append(page)
                    elif img_type == 'ReducedResolution':
                        h = page.shape[0] if len(page.shape) >= 2 else 0
                        reduced_levels.setdefault(h, []).append(page)

                if not full_res_pages:
                    return []

                full_h = full_res_pages[0].shape[0]
                full_w = full_res_pages[0].shape[1] if len(full_res_pages[0].shape) >= 2 else 0
                n_ch = len(full_res_pages)
                bytes_per_pixel = full_res_pages[0].dtype.itemsize

                def _level_bytes(h, w, n):
                    return h * w * n * bytes_per_pixel

                # Start with full resolution; step down through pyramid
                # levels until the total memory fits the budget
                use_pages = full_res_pages
                ds_factor = 1.0

                if _level_bytes(full_h, full_w, n_ch) > MAX_MEMORY_BYTES:
                    # Try pyramid levels largest-first to get the best
                    # resolution that fits the memory budget
                    for h in sorted(reduced_levels.keys(), reverse=True):
                        pages = reduced_levels[h]
                        if len(pages) != n_ch:
                            continue
                        w = pages[0].shape[1] if len(pages[0].shape) >= 2 else 0
                        if _level_bytes(h, w, n_ch) <= MAX_MEMORY_BYTES:
                            use_pages = pages
                            ds_factor = full_h / h
                            break
                    else:
                        # All levels exceed budget; use smallest available
                        for h in sorted(reduced_levels.keys()):
                            pages = reduced_levels[h]
                            if len(pages) == n_ch:
                                use_pages = pages
                                ds_factor = full_h / h
                                break

                # Read channel data
                channel_data = []
                for page in use_pages:
                    channel_data.append(page.asarray())

                h, w = channel_data[0].shape[:2]

            # Build one napari layer per channel
            effective_pixel_um = self.mpp * ds_factor
            for ch_idx in range(n_ch):
                ch_data = channel_data[ch_idx]

                if ch_idx < len(channel_list):
                    ch_obj = channel_list[ch_idx]
                    ch_name = ch_obj.metadata.get('biomarker', ch_obj.name)
                    pseudo_color = ch_obj.metadata.get('pseudo_color', '#FFFFFF')
                else:
                    ch_name = f"CH{ch_idx + 1}"
                    pseudo_color = '#FFFFFF'

                colormap = _hex_to_napari_colormap(pseudo_color)
                if colormap == 'gray':
                    colormap = _FALLBACK_COLORMAPS[ch_idx % len(_FALLBACK_COLORMAPS)]

                ch_kwargs: Dict[str, Any] = {
                    "name": ch_name,
                    "scale": [effective_pixel_um, effective_pixel_um],
                    "translate": list(self.image_translate),
                    "opacity": 0.8,
                    "colormap": colormap,
                    "blending": "additive",
                    "visible": True,
                }
                if self.image_affine is not None:
                    ch_kwargs["affine"] = self.image_affine
                layers.append((ch_data, ch_kwargs, "image"))

            print(
                f"  Loaded {n_ch} QPTIFF channel(s) "
                f"({w}×{h} px, scale={effective_pixel_um:.3f} µm/px)"
            )
        except Exception as e:
            print(f"  [WARNING] QPTIFF channel loading failed: {e}")
            return []

        return layers

    # ==================== Validation ====================

    def validate(self) -> Tuple[bool, List[str]]:
        """
        Validate the Multiplex IF layer.

        Returns:
            (is_valid, error_messages)
        """
        errors: List[str] = []
        warnings: List[str] = []

        if not self.metadata.sample_id:
            warnings.append("Missing sample_id in metadata")

        if self.coordinate_system is None:
            warnings.append("No coordinate system set – using pixel-space defaults")

        if not self.niches:
            errors.append("No niches defined (expected at least one tissue section)")
        else:
            for niche in self.niches:
                if niche.position is None or len(niche.position) < 2:
                    warnings.append(f"Niche '{niche.id}' has an invalid position")

        if not self.channels:
            warnings.append("No fluorescence channels defined")

        for msg in warnings:
            print(f"  [INFO] {msg}")

        return len(errors) == 0, errors


# ==============================================================================
# Plugin
# ==============================================================================

class MultiplexIFLoaderPlugin(OmicsLoaderPlugin):
    """
    Plugin for loading Multiplex Immunofluorescence data.

    Handles OmicsLayer YAML files with a top-level 'MultiplexIF' key,
    as produced by tools/MultiplexIF_layer_generator.py.
    """

    @property
    def omics_type(self) -> str:
        return "MultiplexIF"

    @property
    def display_name(self) -> str:
        return "Multiplex IF"

    @property
    def supported_versions(self) -> List[str]:
        return ["1.0"]

    def detect(self, config: Dict) -> bool:
        """Return True if the config has a top-level 'MultiplexIF' key."""
        return "MultiplexIF" in config

    def load(self, yaml_path: Path) -> MultiplexIFLayer:
        """
        Load Multiplex IF data from a YAML file.

        Args:
            yaml_path: Path to OmicsLayer YAML file

        Returns:
            Populated MultiplexIFLayer

        Raises:
            FileNotFoundError: If yaml_path does not exist
            ValueError: If the file cannot be parsed
        """
        yaml_path = Path(yaml_path)
        if not yaml_path.exists():
            raise FileNotFoundError(f"File not found: {yaml_path}")

        layer = MultiplexIFLayer()
        try:
            layer.load_from_yaml(yaml_path)
        except Exception as e:
            raise ValueError(f"Failed to load Multiplex IF data from {yaml_path.name}: {e}") from e

        is_valid, errors = layer.validate()
        if not is_valid:
            print(f"  [WARNING] Validation issues in {yaml_path.name}:")
            for err in errors:
                print(f"    - {err}")

        return layer

    def save(self, layer: MultiplexIFLayer, yaml_path: Path) -> None:
        """
        Save a Multiplex IF layer to YAML.

        Args:
            layer: MultiplexIFLayer to save
            yaml_path: Output file path

        Raises:
            ValueError: If the layer fails validation
        """
        is_valid, errors = layer.validate()
        if not is_valid:
            raise ValueError(f"Cannot save invalid layer: {errors}")
        layer.save_to_yaml(yaml_path)
