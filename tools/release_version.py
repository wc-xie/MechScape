"""Keep release manifests synchronized with the Python package version."""

import argparse
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    tree = ast.parse((ROOT / "src/mechscape/_version.py").read_text())
    version = ast.literal_eval(tree.body[1].value)
    for name in ["package.json", "package-lock.json"]:
        path = ROOT / "apps/desktop" / name
        document = json.loads(path.read_text())
        versions = [document["version"]]
        if name == "package-lock.json":
            versions.append(document["packages"][""]["version"])
        if args.check:
            if any(value != version for value in versions):
                raise SystemExit("Version mismatch: " + name)
        else:
            document["version"] = version
            if name == "package-lock.json":
                document["packages"][""]["version"] = version
            path.write_text(json.dumps(document, indent=2) + "\n")
    print("Release version:", version)


if __name__ == "__main__":
    main()
