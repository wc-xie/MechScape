"""Platform-local Electron staging without a shell or installed build tools."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "build_desktop.py"
SPEC = importlib.util.spec_from_file_location("mechscape_build_desktop", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
packaging = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packaging)


class DesktopPackagingTests(unittest.TestCase):
    def test_windows_distribution_copies_without_unix_commands(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "Electron with spaces"
            (source / "locales").mkdir(parents=True)
            (source / "electron.exe").write_bytes(b"MZ-test")
            (source / "locales" / "en-US.pak").write_bytes(b"locale")
            (source / "._electron.exe").write_bytes(b"metadata")
            destination = root / "staged Electron"
            with patch.object(packaging.sys, "platform", "win32"), patch.object(
                packaging.subprocess, "run"
            ) as run:
                packaging._stage_electron_distribution(source, destination)
            run.assert_not_called()
            self.assertEqual((destination / "electron.exe").read_bytes(), b"MZ-test")
            self.assertEqual((destination / "locales/en-US.pak").read_bytes(), b"locale")
            self.assertFalse((destination / "._electron.exe").exists())

    def test_windows_archive_override_is_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "electron-win32-x64.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("electron.exe", b"MZ-archive")
                archive.writestr("locales/en-US.pak", b"locale")
                archive.writestr("._electron.exe", b"metadata")
            destination = root / "electron-dist"
            with patch.object(packaging.sys, "platform", "win32"), patch.object(
                packaging.subprocess, "run"
            ) as run:
                packaging._stage_electron_distribution(source, destination)
            run.assert_not_called()
            self.assertEqual((destination / "electron.exe").read_bytes(), b"MZ-archive")
            self.assertTrue((destination / "locales/en-US.pak").is_file())
            self.assertFalse((destination / "._electron.exe").exists())

    def test_macos_directory_retains_symlink_preserving_copy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "Electron"
            source.mkdir()
            destination = Path(directory) / "electron-dist"
            with patch.object(packaging.sys, "platform", "darwin"), patch.object(
                packaging.subprocess, "run"
            ) as run:
                packaging._stage_electron_distribution(source, destination)
            self.assertEqual(run.call_args.args[0], ["cp", "-R", str(source), str(destination)])
            self.assertTrue(run.call_args.kwargs["check"])

    def test_builder_uses_node_entrypoint_as_separate_arguments(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mechscape build ") as directory:
            root = Path(directory)
            entrypoint = root / "node_modules/electron-builder/cli.js"
            entrypoint.parent.mkdir(parents=True)
            entrypoint.write_text("// builder", encoding="utf-8")
            node = r"C:\Program Files\nodejs\node.exe"
            with patch.object(packaging, "WEB_ROOT", root), patch.object(
                packaging.shutil, "which", return_value=node
            ):
                self.assertEqual(packaging._builder_command(), [node, str(entrypoint)])

    def test_missing_distribution_reports_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(SystemExit, "Electron distribution is missing"):
                packaging._stage_electron_distribution(
                    Path(directory) / "missing", Path(directory) / "staged"
                )


if __name__ == "__main__":
    unittest.main()
