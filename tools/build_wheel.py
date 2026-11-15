"""Build on native temporary storage, excluding external-volume metadata."""

from pathlib import Path
import argparse
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", type=Path, default=ROOT / "dist/sdk-0.2.0")
    args = parser.parse_args()
    output = args.outdir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mechscape-wheel-build-") as directory:
        staging = Path(directory)
        for name in ["pyproject.toml", "setup.py", "README.md"]:
            shutil.copyfile(ROOT / name, staging / name)
        shutil.copytree(
            ROOT / "src",
            staging / "src",
            copy_function=shutil.copyfile,
            ignore=shutil.ignore_patterns("._*", "__pycache__", "*.egg-info", ".pytest_cache"),
        )
        local_output = staging / "wheels"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(local_output),
            ],
            cwd=staging,
            check=True,
        )
        for artifact in local_output.glob("*.whl"):
            shutil.copyfile(artifact, output / artifact.name)
    print("Wheel output:", output)


if __name__ == "__main__":
    main()
