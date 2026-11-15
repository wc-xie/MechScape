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
    versions = {
        distribution.metadata["Name"]: distribution.version
        for distribution in importlib.metadata.distributions()
        if distribution.metadata.get("Name")
    }
    document = dict(
        platform=platform.platform(),
        machine=platform.machine(),
        python=sys.version.split()[0],
        packages=dict(sorted(versions.items(), key=lambda item: item[0].lower())),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2) + "\n")
    print("Captured runtime versions:", args.output)


if __name__ == "__main__":
    main()
