"""Exclude filesystem metadata from Python modules on external macOS volumes."""

from pathlib import Path
from setuptools import setup
from setuptools.command.build_py import build_py


class MetadataSafeBuild(build_py):
    def find_package_modules(self, *args, **kwargs):
        return [
            item
            for item in super().find_package_modules(*args, **kwargs)
            if not Path(item[2]).name.startswith("._")
        ]


setup(cmdclass={"build_py": MetadataSafeBuild})
