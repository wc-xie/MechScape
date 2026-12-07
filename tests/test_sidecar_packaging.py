"""Find Windows packaging interpreters without discarding a working sidecar."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "build_sidecar.py"
SPEC = importlib.util.spec_from_file_location("mechscape_build_sidecar", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
packaging = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packaging)


class SidecarPackagingTests(unittest.TestCase):
    def test_windows_virtualenv_interpreter_is_in_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory)
            executable = prefix / "Scripts" / "python.exe"
            executable.parent.mkdir()
            executable.touch()
            with patch.object(packaging.os, "name", "nt"):
                self.assertEqual(packaging._python_in(prefix), executable)

    def test_windows_conda_interpreter_is_in_environment_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory)
            executable = prefix / "python.exe"
            executable.touch()
            with patch.object(packaging.os, "name", "nt"):
                self.assertEqual(packaging._python_in(prefix), executable)

    def test_unavailable_interpreter_preserves_previous_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "sidecar"
            output.mkdir()
            previous = output / "mechscape-server.exe"
            previous.write_bytes(b"previous-build")
            with patch.object(packaging, "OUTPUT", output), patch.object(
                packaging, "resolve_python", side_effect=SystemExit("No packaging environment")
            ), patch.object(packaging.subprocess, "run") as run:
                with self.assertRaisesRegex(SystemExit, "No packaging environment"):
                    packaging.main()
            run.assert_not_called()
            self.assertEqual(previous.read_bytes(), b"previous-build")


if __name__ == "__main__":
    unittest.main()
