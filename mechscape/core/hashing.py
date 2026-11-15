"""
Content hashing for the workflow cache (RFC §5.7): a stage is skipped when the
hash of its inputs + config is unchanged since the recorded run.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def hash_config(config: Any) -> str:
    """Stable hash of a JSON-able config (pydantic model, dict, ...)."""
    if hasattr(config, "model_dump"):
        payload = config.model_dump(mode="json")
    else:
        payload = config
    blob = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def hash_path(path: str | Path, *, sample_bytes: int = 1 << 20) -> str:
    """
    Cheap fingerprint of a file or directory tree: relative name + size + mtime
    of every file (plus a content sample for small files).  Not cryptographic —
    good enough to detect "inputs changed since last run".
    """
    path = Path(path)
    h = hashlib.sha256()
    files = sorted(path.rglob("*")) if path.is_dir() else [path]
    for f in files:
        if not f.is_file():
            continue
        st = f.stat()
        h.update(str(f.relative_to(path) if path.is_dir() else f.name).encode())
        h.update(str(st.st_size).encode())
        h.update(str(int(st.st_mtime)).encode())
        if st.st_size <= sample_bytes:
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


def combined_hash(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode())
    return h.hexdigest()[:16]
