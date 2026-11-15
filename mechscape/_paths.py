"""
Locations of the legacy ``tools/`` code that MechScape reuses as engine backends.

The Phase-1..4 ops call the existing, tested implementations in ``tools/`` rather
than re-deriving the maths:

    tools/bioafm_image_merger/   -> stage 1 optical tile merge
    tools/jpkreader/             -> JPK metadata / curve reading
    tools/afm_microrheology/     -> optional inline force-curve fitting

These are not importable packages on their own, so we prepend the repo root and
``tools/`` to ``sys.path`` on demand.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"


def ensure_tools_on_path() -> None:
    """Make ``bioafm_image_merger``, ``jpkreader``, ``afm_microrheology`` importable."""
    for p in (REPO_ROOT, TOOLS_DIR):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
