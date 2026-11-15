"""Capture the exact tested CPU runtime for a platform release artifact."""

import argparse
import importlib.metadata
import json
from pathlib import Path
import platform
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    versions = {}
    unreadable_metadata = 0
    for distribution in importlib.metadata.distributions():
        try:
            name = distribution.metadata.get("Name")
            version = distribution.version
        except (UnicodeDecodeError, OSError):
            # External Mac volumes expose AppleDouble ._*.egg-info files to
            # importlib.metadata. Account for unreadable entries explicitly.
            unreadable_metadata += 1
            continue
        if name:
            # Metadata follows import-path order. Preserve the active overlay
            # instead of replacing it with a lower-priority installed version.
            versions.setdefault(name, version)
    document = dict(
        platform=platform.platform(),
        machine=platform.machine(),
        python=sys.version.split()[0],
        packages=dict(sorted(versions.items(), key=lambda item: item[0].lower())),
        unreadable_metadata=unreadable_metadata,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2) + "\n")
    print("Captured runtime versions:", args.output)


if __name__ == "__main__":
    main()
