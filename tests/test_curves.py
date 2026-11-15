import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd

from mechscape.io.curves import _resolve_source


def test_resolve_source_uses_build_layer_provenance(tmp_path):
    acquisition_dir = tmp_path / "acquisitions"
    acquisition_dir.mkdir()
    acquisition = acquisition_dir / "map-001.jpk-force-map"
    acquisition.touch()
    store = SimpleNamespace(
        path=tmp_path / "project.mscape.zarr",
        manifest={},
        provenance=lambda: {
            "build_layer": [{"params": {"base_dir": str(acquisition_dir)}}]
        },
    )

    assert _resolve_source(store, pd.Series({"source_file": acquisition.name})) == acquisition


def test_resolve_source_finds_raw_file_after_project_folder_is_moved(tmp_path):
    moved_root = tmp_path / "renamed-sample"
    acquisition_dir = moved_root / "1um_resolution"
    acquisition_dir.mkdir(parents=True)
    acquisition = acquisition_dir / "qi-data-001.jpk-qi-data"
    acquisition.touch()
    store = SimpleNamespace(
        path=moved_root / "project.mscape.zarr",
        manifest={"_pipeline_config": {"import_scans": {"base_dir": str(tmp_path / "old-sample")}}},
        provenance=lambda: {},
    )

    assert _resolve_source(
        store,
        pd.Series({"source_file": str(tmp_path / "old-sample" / "1um_resolution" / acquisition.name)}),
    ) == acquisition


def test_resolve_source_uses_compact_snapshot_export_location(tmp_path):
    mounted_project = tmp_path / "mounted" / "sample"
    mounted_project.mkdir(parents=True)
    acquisition = mounted_project / "map-001.jpk-force-map"
    acquisition.touch()
    original_store = mounted_project / "sample.mscape.zarr"

    extracted = tmp_path / "extracted"
    extracted.mkdir()
    extracted_store = extracted / "data.mscape.zarr"
    (extracted / "snapshot.json").write_text(
        json.dumps({"source_store": str(original_store)})
    )
    store = SimpleNamespace(
        path=extracted_store,
        manifest={"_pipeline_config": {"build_layer": {"base_dir": "/offline/old-sample"}}},
        provenance=lambda: {},
    )

    assert _resolve_source(
        store,
        pd.Series({"source_file": f"/offline/old-sample/{acquisition.name}"}),
    ) == acquisition


def test_curve_loader_import_does_not_eagerly_load_scipy():
    tools_dir = Path(__file__).resolve().parents[1] / "src"
    environment = {**os.environ, "PYTHONPATH": str(tools_dir)}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from mechscape._backends.afm_microrheology.io import JPKForceMapLoader; "
                "assert JPKForceMapLoader; "
                "assert 'scipy' not in sys.modules"
            ),
        ],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
