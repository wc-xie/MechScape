"""Dependency boundaries are executable maintenance rules."""

import ast
from pathlib import Path
import subprocess
import sys
import os
import pytest

SOURCE = Path(__file__).resolve().parents[1] / "src/mechscape"


@pytest.mark.parametrize(
    "folder,forbidden",
    [
        (
            "models",
            (
                "mechscape.application",
                "mechscape.io",
                "mechscape.sdk",
                "mechscape.api",
                "mechscape.server",
            ),
        ),
        (
            "science",
            ("mechscape.application", "mechscape.sdk", "mechscape.api", "mechscape.server"),
        ),
        ("io", ("mechscape.application", "mechscape.sdk", "mechscape.api", "mechscape.server")),
        (
            "application",
            ("mechscape.sdk", "mechscape.api", "mechscape.server", "fastapi", "uvicorn"),
        ),
        ("sdk", ("mechscape.api", "mechscape.server", "fastapi", "uvicorn", "napari")),
    ],
)
def test_dependency_direction(folder, forbidden):
    violations = []
    for file in (SOURCE / folder).rglob("*.py"):
        if file.name.startswith("._"):
            continue
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = (
                [node.module]
                if isinstance(node, ast.ImportFrom) and node.module
                else [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            for name in names:
                if any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden):
                    violations.append(f"{file.relative_to(SOURCE)}:{node.lineno}: {name}")
    assert not violations, "\n".join(violations)


def test_sdk_metadata_import_has_no_gui_server_or_scientific_side_effects():
    env = {**os.environ, "PYTHONPATH": str(SOURCE.parent)}
    code = "import sys; from mechscape import Project, Pipeline, RunHandle; assert not any(name in sys.modules for name in ['fastapi','uvicorn','napari','scipy','PyQt5','PySide6'])"
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_no_runtime_import_path_mutation():
    files = [
        p
        for p in SOURCE.rglob("*.py")
        if not p.name.startswith("._")
        and not any(part in {"example", "examples", "__pycache__"} for part in p.parts)
    ]
    for file in files:
        assert "sys.path.insert(" not in file.read_text(encoding="utf-8"), str(file)
