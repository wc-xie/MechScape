"""
Manual registration: an explicit translate / scale / rotate correction applied
to the tissue image relative to the measurement sites.  Replaces the drag-the-
image workflow of ``tools/Mechanomics_coordinate_registration.py``.
"""

from __future__ import annotations

import numpy as np


def manual_correction(
    translate_um: tuple[float, float] = (0.0, 0.0),
    scale: tuple[float, float] = (1.0, 1.0),
    rotation_deg: float = 0.0,
    about: tuple[float, float] | None = None,
) -> np.ndarray:
    """
    3x3 homogeneous xy->xy correction in the target (stage µm) frame:
    scale then rotate about ``about`` (default origin), then translate.
    """
    cx, cy = about or (0.0, 0.0)
    theta = np.deg2rad(rotation_deg)
    c, s = np.cos(theta), np.sin(theta)

    to_origin = np.array([[1, 0, -cx], [0, 1, -cy], [0, 0, 1]], float)
    S = np.array([[scale[0], 0, 0], [0, scale[1], 0], [0, 0, 1]], float)
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)
    back = np.array([[1, 0, cx], [0, 1, cy], [0, 0, 1]], float)
    Tr = np.array([[1, 0, translate_um[0]], [0, 1, translate_um[1]], [0, 0, 1]], float)

    return Tr @ back @ R @ S @ to_origin
