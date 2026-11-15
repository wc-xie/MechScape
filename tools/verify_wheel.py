"""Install a built wheel into a temporary target and exercise it outside the checkout."""

from __future__ import annotations
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    candidates = list((ROOT / "dist").glob("*.whl"))
    wheel = args.wheel or (max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None)
    if wheel is None:
        raise SystemExit("Build a wheel first or pass --wheel")
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        assert not any("/._" in n or "__pycache__" in n or n.endswith(".ipynb") for n in names), (
            "Generated metadata entered the wheel"
        )
        for required in [
            "mechscape/_backends/afm_microrheology/io/jpk_loader.py",
            "mechscape/sdk/project.py",
            "mechscape/application/project.py",
            "mechscape/py.typed",
        ]:
            assert required in names, required
    with tempfile.TemporaryDirectory(prefix="mechscape-wheel-check-") as directory:
        target = Path(directory) / "installed"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-deps",
                "--no-index",
                "--target",
                str(target),
                str(wheel.resolve()),
            ],
            check=True,
            cwd=directory,
        )
        # The only explicit import path is the installed wheel, never repository source.
        code = """import sys, pathlib, runpy, importlib.abc
sys.path.insert(0, sys.argv[1])
class DenyUIAndServer(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'fastapi','uvicorn','napari','qtpy','PyQt5','PyQt6','PySide2','PySide6'}:
            raise AssertionError('Headless SDK imported '+fullname)
sys.meta_path.insert(0,DenyUIAndServer())
import mechscape
assert pathlib.Path(mechscape.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve())
assert mechscape.__version__=='0.2.0'
from mechscape._backends.afm_microrheology.io import JPKForceMapLoader
from mechscape._backends.jpkreader.dynamic_metadata import create_dynamic_metadata
assert JPKForceMapLoader and create_dynamic_metadata
runpy.run_path(sys.argv[2],run_name='__main__')
print('Installed wheel verified outside the checkout without GUI or server imports.')
"""
        env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
        env.setdefault("NUMBA_CACHE_DIR", str(Path(directory) / "numba"))
        env.setdefault("MPLCONFIGDIR", str(Path(directory) / "matplotlib"))
        subprocess.run(
            [sys.executable, "-I", "-c", code, str(target), str(ROOT / "examples/sdk_workflow.py")],
            check=True,
            cwd=directory,
            env=env,
        )


if __name__ == "__main__":
    main()
