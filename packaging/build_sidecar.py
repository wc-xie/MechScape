"""Build the platform-local Python sidecar for Electron packaging."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(
    os.environ.get("MECHSCAPE_SIDECAR_OUTPUT", str(ROOT / "dist-sidecar"))
).expanduser().resolve()


def _remove_appledouble(path: Path) -> None:
    """Remove Finder metadata files created while copying onto external volumes."""
    for metadata in path.rglob("._*"):
        metadata.unlink(missing_ok=True)


def _python_in(prefix: Path) -> Path:
    if os.name == "nt":
        # stdlib/uv virtual environments use Scripts; conda environments keep
        # the interpreter directly in their environment prefix.
        virtualenv_python = prefix / "Scripts" / "python.exe"
        if virtualenv_python.is_file():
            return virtualenv_python
    return prefix / ("python.exe" if os.name == "nt" else "bin/python")


def _is_build_environment(executable: Path) -> bool:
    if not executable.exists():
        return False
    probe = (
        "import fastapi, PyInstaller, SimpleITK, spatialdata, zarr; "
        "assert int(zarr.__version__.split('.')[0]) < 3"
    )
    return subprocess.run(
        [str(executable), "-c", probe],
        env={
            **os.environ,
            "NUMBA_CACHE_DIR": str(Path(tempfile.gettempdir()) / "mechscape-numba-cache"),
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0


def resolve_python() -> Path:
    requested = os.environ.get("MECHSCAPE_PYTHON")
    if requested:
        executable = Path(requested).expanduser().resolve()
        if not _is_build_environment(executable):
            raise SystemExit(
                "MECHSCAPE_PYTHON must provide PyInstaller, FastAPI, SpatialData, and Zarr 2"
            )
        return executable

    candidates = [_python_in(ROOT / ".venv"), Path(sys.executable)]
    conda = shutil.which("conda")
    if conda:
        try:
            result = subprocess.run(
                [conda, "env", "list", "--json"], capture_output=True, text=True, check=True
            )
            candidates.extend(_python_in(Path(prefix)) for prefix in json.loads(result.stdout)["envs"])
        except (OSError, ValueError, subprocess.CalledProcessError, KeyError):
            pass
    for executable in candidates:
        if _is_build_environment(executable):
            return executable
    raise SystemExit(
        "No packaging environment found. Install the server and PyInstaller in .venv, "
        "or set MECHSCAPE_PYTHON to a compatible Python executable."
    )


def main() -> None:
    python_executable = resolve_python()
    shutil.rmtree(OUTPUT, ignore_errors=True)
    work_root = Path(tempfile.mkdtemp(prefix="mechscape-pyinstaller-"))
    print(f"Building sidecar with {python_executable}")
    command = [
            str(python_executable),
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--name",
            "mechscape-server",
            "--paths",
            str(ROOT / "src"),
            "--hidden-import",
            "mechscape._backends.afm_microrheology",
            # Figure exports choose SVG at runtime; the static import graph
            # otherwise includes only the default raster backend.
            "--hidden-import",
            "matplotlib.backends.backend_svg",
            # imagecodecs imports compression backends lazily.  PyInstaller's
            # import graph otherwise keeps only ``_shared`` and linked SVS
            # JPEG tiles fail at runtime with a DelayedImportError.
            "--collect-all",
            "imagecodecs",
            # SimpleITK ships a native extension and support libraries.  Keep
            # them together in the sidecar rather than depending on a system
            # installation on the user's Mac.
            "--collect-all",
            "SimpleITK",
            "--exclude-module",
            "PyQt5",
            "--exclude-module",
            "PyQt6",
            "--exclude-module",
            "PySide2",
            "--exclude-module",
            "PySide6",
            "--exclude-module",
            "tkinter",
            "--exclude-module",
            "IPython",
            "--exclude-module",
            "pytest",
            "--exclude-module",
            "torch",
            "--exclude-module",
            "torchvision",
            "--exclude-module",
            "torchaudio",
            "--exclude-module",
            "tensorflow",
            "--exclude-module",
            "sphinx",
            "--exclude-module",
            "docutils",
            "--exclude-module",
            "openpyxl",
            "--exclude-module",
            "zmq",
            "--exclude-module",
            "notebook",
            "--exclude-module",
            "jupyter",
            "--exclude-module",
            "boto3",
            "--exclude-module",
            "botocore",
            "--exclude-module",
            "s3fs",
            "--exclude-module",
            "aiobotocore",
            "--distpath",
            str(OUTPUT),
            "--workpath",
            str(work_root / "work"),
            "--specpath",
            str(work_root),
            str(ROOT / "packaging" / "sidecar_entry.py"),
        ]
    try:
        env = {
            **os.environ,
            "COPYFILE_DISABLE": "1",
            "NUMBA_CACHE_DIR": str(Path(tempfile.gettempdir()) / "mechscape-numba-cache"),
            "PYINSTALLER_CONFIG_DIR": str(
                Path(tempfile.gettempdir()) / "mechscape-pyinstaller-config"
            ),
        }
        subprocess.run(command, cwd=ROOT, env=env, check=True)
        _remove_appledouble(OUTPUT)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)


if __name__ == "__main__":
    main()
