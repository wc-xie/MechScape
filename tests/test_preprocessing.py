from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest
from pydantic import ValidationError

from mechscape.models.recipes import PreprocessRecipe, RecipeNode, RecipeEdge, import_jpk_recipe, native_recipe, recipe_issues
from mechscape.science.curves.engine import _execute, run_curve
from mechscape.application.processing.curve_workflow import normalized_curve, run_batch

JPK_FIXTURE = Path(__file__).parent / "data/jpk_recipe.properties"


@pytest.fixture
def jpk_package(tmp_path):
    package = tmp_path / "example.jpk-proc-force"
    with ZipFile(package, "w") as archive:
        archive.writestr("header.properties", JPK_FIXTURE.read_bytes())
    return package


def test_jpk_recipe_preserves_segment_specific_geometry_and_blocks_uncertified_run(jpk_package):
    recipe = import_jpk_recipe(jpk_package)
    assert len(recipe.nodes) == 13
    assert recipe.nodes[4].parameters["geometry"] == "triangular-pyramid"
    assert recipe.nodes[9].parameters["geometry"] == "sphere"
    assert recipe.nodes[9].parameters["tip_parameter"] == 3e-8
    assert recipe.nodes[11].segment == "retract"
    assert recipe.nodes[11].ordinal == 2
    pauses = [node for node in recipe.nodes if node.operation == "exponential"]
    assert [(node.ordinal, node.parameters["channel"]) for node in pauses] == [(0, "height"), (1, "force")]
    assert any("equivalence" in issue for issue in recipe_issues(recipe))
    with pytest.raises(ValueError, match="verified"):
        run_curve(recipe, None, None)


def test_graph_rejects_cycles_disconnected_nodes_and_wrong_port_types():
    raw = native_recipe().model_dump()
    raw["edges"].append({"source": "elasticity", "target": "baseline"})
    with pytest.raises(ValidationError, match="Incompatible"):
        PreprocessRecipe.model_validate(raw)
    raw = native_recipe().model_dump()
    raw["edges"] = [edge for edge in raw["edges"] if edge["target"] != "calibrate"]
    with pytest.raises(ValidationError, match="connection"):
        PreprocessRecipe.model_validate(raw)
    raw = native_recipe().model_dump()
    raw["nodes"].append(RecipeNode(id="baseline2", operation="baseline", label="second baseline").model_dump())
    raw["edges"] = [e for e in raw["edges"] if not (e["source"] == "calibrate" and e["target"] == "baseline")]
    raw["edges"] += [{"source": "baseline", "target": "baseline2"}, {"source": "baseline2", "target": "baseline"}]
    with pytest.raises(ValidationError, match="cycle"):
        PreprocessRecipe.model_validate(raw)


def test_unknown_jpk_operation_preserves_properties_and_blocks_execution(tmp_path):
    payload = JPK_FIXTURE.read_bytes()
    payload = payload.replace(b"operations.count=11", b"operations.count=12")
    payload += b"\noperation.11.type=operation-vendor-only\noperation.11.fit-range.range.min=0\noperation.11.fit-range.range.max=1\n"
    package = tmp_path / "unknown.jpk-proc-force"
    with ZipFile(package, "w") as archive:
        archive.writestr("header.properties", payload)
    recipe = import_jpk_recipe(package)
    unknown = next(node for node in recipe.nodes if node.operation == "unsupported")
    assert unknown.parameters["jpk"]["type"] == "operation-vendor-only"
    assert any("unsupported vendor" in message for message in recipe_issues(recipe))


def test_fingerprint_tracks_scientific_parameters_not_layout():
    original = native_recipe()
    changed = original.model_copy(deep=True)
    changed.nodes[0].position["x"] += 100
    assert original.fingerprint() == changed.fingerprint()
    changed.nodes[2].parameters["range_max"] = .2
    assert original.fingerprint() != changed.fingerprint()


def test_malformed_recipe_is_rejected_without_extracting_members(tmp_path):
    path = tmp_path / "bad.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("../escape", "data")
        archive.writestr("header.properties", "jpk-data-file=other\noperations.count=11")
    with pytest.raises(ValueError, match="Expected"):
        import_jpk_recipe(path)
    assert not (tmp_path.parent / "escape").exists()


def test_native_hertz_fit_recovers_known_modulus_in_si_units():
    modulus, radius, nu, k = 1200, 10e-6, .5, .1
    indentation = np.linspace(0, 2e-6, 200)
    force = 4 / 3 * modulus / (1 - nu ** 2) * np.sqrt(radius) * indentation ** 1.5
    deflection = force / k
    height = -indentation - deflection
    context = {"segments": [{"id": 0, "style": "extend", "height": height, "deflection": deflection, "force": force, "time": np.arange(200), "frequency": None}], "contact": {"height": 0, "deflection": 0}, "spring_constant": k}
    node = native_recipe().nodes[4]
    _, metrics, plots = _execute(node, context)
    assert metrics["young_modulus"] == pytest.approx(modulus, rel=1e-10)
    assert metrics["residual_rms_n"] < 1e-20
    assert plots[0]["x_unit"] == "m"


def test_modulation_recovers_known_storage_loss_and_phase():
    frequency, young, phase, radius, nu, k = 10, 500, 30, 10e-6, .5, .1
    t = np.linspace(0, 1, 4000, endpoint=False)
    mean, amplitude = 2e-6, 2e-8
    indent = mean + amplitude * np.sin(2 * np.pi * frequency * t)
    stiffness = 2 * np.sqrt(radius * mean) / (1 - nu ** 2)
    force = 1e-9 + young * stiffness * amplitude * np.sin(2 * np.pi * frequency * t + np.radians(phase))
    deflection = force / k
    segment = {"id": 3, "style": "modulation", "height": -indent - deflection, "deflection": deflection, "force": force, "time": t, "frequency": frequency}
    context = {"segments": [segment], "contact": {"height": 0, "deflection": 0}, "spring_constant": k}
    node = next(node for node in native_recipe().nodes if node.id == "modulation")
    _, metrics, _ = _execute(node, context)
    result = metrics["frequency_10"]
    assert result["young_modulus"] == pytest.approx(young, rel=1e-10)
    assert result["phase_delta_deg"] == pytest.approx(phase, abs=1e-8)
    assert result["storage_modulus"] == pytest.approx(young * np.cos(np.radians(phase)))
    assert result["loss_modulus"] == pytest.approx(young * .5)


def test_pause_metadata_uses_protocol_controls_not_environment_feedback():
    from mechscape._paths import ensure_tools_on_path

    from mechscape._backends.afm_microrheology.io.jpk_loader import _parse_global_segments
    prefix = "force-settings"
    props = {f"{prefix}.segments.size": "5"}
    controls = [("constant-force-pause", "feedback-on"),
                ("constant-height-pause", "constant-height"),
                ("", ""), ("constant-force-pause", "constant-height"),
                ("", "feedback-on")]
    for index, (kind, option) in enumerate(controls):
        props.update({f"{prefix}.segment.{index}.style": "pause",
                      f"{prefix}.segment.{index}.type": kind,
                      f"{prefix}.segment.{index}.pause-option.type": option,
                      f"{prefix}.segment.{index}.environment.feedback-mode": "contact"})
    segments = _parse_global_segments(props, prefix)
    assert [segments[i]["control_mode"] for i in range(5)] == [
        "constant_force", "constant_height", "unknown", "unknown", "constant_force"]


def pause_context():
    t = np.linspace(0, .5, 1025)
    return {"segments": [
        {"id": 5, "style": "pause", "time": t, "control_mode": "constant_height",
         "height": np.full_like(t, -2e-6), "force": 1e-9 + 2e-9 * np.exp(-t / .15)},
        {"id": 2, "style": "pause", "time": t, "control_mode": "constant_force",
         "height": -3e-6 + 1e-6 * np.exp(-t / .08), "force": np.full_like(t, 3e-9)},
    ]}


@pytest.mark.parametrize("node_id,segment_id,tau,channel,kind", [
    ("creep", 2, .08, "height", "creep_retardation"),
    ("relaxation", 5, .15, "force", "force_relaxation"),
])
def test_pause_branches_select_control_mode_and_recover_response(node_id, segment_id, tau, channel, kind):
    node = next(node for node in native_recipe().nodes if node.id == node_id)
    _, metrics, plots = _execute(node, pause_context())
    assert list(metrics) == [f"pause_{segment_id}"]
    result = metrics[f"pause_{segment_id}"]
    assert result["time_constant_s"] == pytest.approx(tau, rel=1e-6)
    assert result["response_channel"] == channel
    assert result["unit"] == ("m" if channel == "height" else "N")
    assert result["time_constant_kind"] == kind
    assert result["mode_source"] == "acquisition"
    assert result["held_span"] == 0
    assert len(plots) == 2
    assert "fitted" in plots[0]
    assert plots[1]["y_unit"] != plots[0]["y_unit"]


def test_unknown_pause_mode_requires_explicit_single_pause_override():
    context = pause_context()
    for segment in context["segments"]:
        segment["control_mode"] = "unknown"
    node = next(node for node in native_recipe().nodes if node.id == "creep")
    with pytest.raises(ValueError, match="control metadata"):
        _execute(node, context)
    raw = node.model_dump()
    raw["parameters"]["allow_unknown_mode"] = True
    with pytest.raises(ValidationError, match="one pause occurrence"):
        RecipeNode.model_validate(raw)
    raw["ordinal"] = 1
    _, metrics, _ = _execute(RecipeNode.model_validate(raw), context)
    assert metrics["pause_2"]["mode_source"] == "recipe_override"
    assert metrics["pause_2"]["control_mode"] == "constant_force"
    raw["ordinal"] = 0
    context["segments"][0]["control_mode"] = "constant_height"
    with pytest.raises(ValueError, match="control metadata"):
        _execute(RecipeNode.model_validate(raw), context)


@pytest.mark.parametrize("mode,channel", [("constant_force", "force"), ("constant_height", "height")])
def test_pause_control_mode_rejects_wrong_response_channel(mode, channel):
    with pytest.raises(ValidationError, match="requires a"):
        RecipeNode(id="pause", operation="exponential", label="Pause", segment="pause",
                   parameters={"pause_mode": mode, "channel": channel})


def test_control_specific_pause_recipe_requires_new_engine_version():
    payload = native_recipe().model_dump()
    payload["engine_version"] = "1.0.0"
    with pytest.raises(ValidationError, match="engine 1.1.0"):
        PreprocessRecipe.model_validate(payload)


def test_legacy_pause_recipe_keeps_parameters_fingerprint_and_response():
    import hashlib
    import json
    recipe = PreprocessRecipe(engine_version="1.0.0", nodes=[
        RecipeNode(id="source", operation="source", label="Raw"),
        RecipeNode(id="calibrate", operation="calibrate", label="Calibrate"),
        RecipeNode(id="pause", operation="exponential", label="Pause", segment="pause"),
        RecipeNode(id="results", operation="results", label="Results"),
    ], edges=[RecipeEdge(source=a, target=b) for a, b in [
        ("source", "calibrate"), ("calibrate", "pause"), ("pause", "results")]])
    payload = recipe.model_dump(exclude={"name"})
    for node in payload["nodes"]:
        node.pop("position")
        node.pop("label")
    expected = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    restored = PreprocessRecipe.model_validate_json(recipe.model_dump_json())
    assert restored.fingerprint() == expected
    node = restored.nodes[2]
    assert "pause_mode" not in node.parameters
    assert "allow_unknown_mode" not in node.parameters
    _, metrics, plots = _execute(node, pause_context())
    assert set(metrics) == {"pause_2", "pause_5"}
    assert all(result["unit"] == "N" for result in metrics.values())
    assert all("control_mode" not in result for result in metrics.values())
    assert all(plot["y_unit"] == "N" for plot in plots)


def test_managed_pause_metadata_and_legacy_enrichment_preserve_arrays(tmp_path):
    from mechscape._paths import ensure_tools_on_path
    from mechscape.application.processing.curve_workflow import _write_normalized, atomic_json, sha256

    from mechscape._backends.afm_microrheology.io import FileMetadata, ForceCurveData, SegmentData
    metadata = FileMetadata("raw.jpk-force-map", "raw", .1, 1e-8, 0, 0, 1e-5, 1e-5, 1, 1, 1, 2)
    segments = [SegmentData(s["id"], "pause", len(s["time"]), .5, 0, 0, 0, False, 0,
                            time=s["time"], height=s["height"], vdeflection=s["force"] / .1,
                            control_mode=s["control_mode"]) for s in pause_context()["segments"]]
    curve = ForceCurveData(99, 99, 0, 0, segments)
    _write_normalized(tmp_path / "99", metadata, [curve])
    _, restored = normalized_curve(tmp_path / "99", 99)
    assert [s.control_mode for s in restored.segments] == ["constant_height", "constant_force"]
    for segment in segments:
        segment.control_mode = "unknown"
    _write_normalized(tmp_path / "98", metadata, [ForceCurveData(98, 98, 0, 0, segments)])
    before = sha256(tmp_path / "98.zip")
    atomic_json(tmp_path / "protocol.json", {"98": {
        "5": {"control_mode": "constant_height", "control_type": "constant-height-pause", "pause_option": "constant-height"},
        "2": {"control_mode": "constant_force", "control_type": "constant-force-pause", "pause_option": "feedback-on"}}})
    _, enriched = normalized_curve(tmp_path / "98", 98)
    assert [s.control_mode for s in enriched.segments] == ["constant_height", "constant_force"]
    assert enriched.segments[1].pause_option == "feedback-on"
    assert sha256(tmp_path / "98.zip") == before
    for original, actual in zip(segments, enriched.segments):
        np.testing.assert_array_equal(actual.time, original.time)
        np.testing.assert_array_equal(actual.height, original.height)
        np.testing.assert_array_equal(actual.vdeflection, original.vdeflection)


def test_batch_cancellation_resumes_and_managed_curve_roundtrips(tmp_path, monkeypatch):
    from mechscape.preprocess import curve_workflow as workflow
    from mechscape._paths import ensure_tools_on_path

    from mechscape._backends.afm_microrheology.io import FileMetadata, ForceCurveData, SegmentData
    path = tmp_path / "raw.jpk-force-map"
    path.write_bytes(b"source untouched")
    metadata = FileMetadata(str(path), "raw", .1, 1e-8, 0, 0, 1e-5, 1e-5, 2, 1, 2, 1)
    seg = SegmentData(0, "retract", 50, 1, 0, 0, 0, False, 0, time=np.arange(50) / 50, height=np.zeros(50), vdeflection=-np.sin(np.arange(50) / 50) * 1e-9)
    curves = [ForceCurveData(i, i, 0, 0, [seg]) for i in [3, 8]]
    acquisition = SimpleNamespace(id="scan", raw_path=path, grid_x=2, grid_y=1)
    monkeypatch.setattr(workflow, "selected_acquisitions", lambda *_: [acquisition])
    monkeypatch.setattr(workflow, "iter_curves", lambda *_: iter((metadata, c) for c in curves))
    monkeypatch.setattr(workflow, "acquisition_curve_count", lambda *_: 2)
    recipe = native_recipe()
    recipe.nodes = [n for n in recipe.nodes if n.operation in {"source", "calibrate", "adhesion", "results"}]
    recipe.edges = [RecipeEdge(source="source", target="calibrate"), RecipeEdge(source="calibrate", target="adhesion"), RecipeEdge(source="adhesion", target="results")]
    recipe = PreprocessRecipe.model_validate(recipe.model_dump())
    store = SimpleNamespace(path=tmp_path / "project.zarr", manifest={})
    store.path.mkdir()
    events = []
    first = run_batch(store, tmp_path, recipe, retention="managed", cancelled=lambda: len(events) >= 1, progress=lambda **event: events.append(event))
    assert first["status"] == "cancelled"
    second = run_batch(store, tmp_path, recipe, retention="managed")
    assert second["status"] == "done"
    assert second["id"] == first["id"]
    assert second["completed"] == 2
    assert path.read_bytes() == b"source untouched"
    normalized = store.path / "preprocessing/raw" / second["sources"][0]["sha256"] / "8"
    restored_meta, restored_curve = normalized_curve(normalized, 8)
    assert restored_curve.curve_index == 8
    np.testing.assert_array_equal(restored_curve.segments[0].vdeflection, seg.vdeflection)
    assert restored_meta.spring_constant == metadata.spring_constant
    assert normalized.with_suffix(".zip").is_file()
    assert not normalized.exists()
    from mechscape.application.processing.curve_workflow import sha256
    store.manifest["preprocess_raw_sources"] = second["sources"]
    path.unlink()
    monkeypatch.setattr(workflow, "selected_acquisitions", lambda *_: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(workflow, "project_acquisitions", lambda *_: [acquisition])
    third = run_batch(store, tmp_path, recipe, retention="managed")
    assert third["completed"] == 2
    assert third["id"] != second["id"]


def test_activation_preserves_registration_and_original_measurements(tmp_path):
    import json
    import pandas as pd
    from anndata import AnnData
    from mechscape.application.processing.curve_workflow import activate_run, atomic_json
    table = AnnData(X=np.array([[111., 2e-9]], dtype="float32"),
        obs=pd.DataFrame({"niche_id": ["n1"], "acquisition_id": ["scan"], "curve_index": [3]}, index=["n1"]),
        var=pd.DataFrame({"unit": ["Pa", "N"], "source": ["JPK", "JPK"]}, index=["young_modulus", "adhesion"]),
        obsm={"spatial_registered": np.array([[120., 230.]])})
    table.layers["freq_10"] = np.array([[100., np.nan]])
    table.uns["frequency_layers"] = json.dumps({"10": "freq_10"})
    table.uns["spatialdata_attrs"] = {"region": "mech_sites", "region_key": "region", "instance_key": "instance_id"}
    store = SimpleNamespace(path=tmp_path / "data.zarr", sdata=SimpleNamespace(tables={"mech": table}),
        manifest={"scan_catalog": {"acquisitions": [{"id": "scan", "collection_id": "c", "channels": [], "processed": False}], "collections": [{"id": "c"}]}},
        persist_attrs=lambda: None, add_provenance=lambda *args, **kwargs: None)
    store.put_table = lambda value: store.sdata.tables.update(mech=value)
    root = store.path / "preprocessing"
    root.mkdir(parents=True)
    run = "abcdef0123456789"
    atomic_json(root / "runs" / run / "run.json", {"status": "done", "recipe": native_recipe().model_dump(), "retention": "managed", "sources": [], "completed": 1, "failed": 0, "identity": "test"})
    atomic_json(root / "runs" / run / "curves" / "scan-3.json", {"acquisition_id": "scan", "curve_index": 3, "qc": [], "nodes": [{"status": "done", "metrics": {"young_modulus": 222., "frequency_10": {"frequency_hz": 10., "young_modulus": 150., "storage_modulus": 130., "loss_modulus": 50., "loss_tangent": 50/130}}}]})
    (root / "runs" / run / "curves" / "._scan-3.json").write_bytes(b"\xb0AppleDouble")
    activate_run(store, run)
    active = store.sdata.tables["mech"]
    assert "spatialdata_attrs" not in active.uns
    assert active.X[0, 0] == 222
    assert len(json.loads(active.uns["frequency_layers"])) == 1
    collection = store.manifest["scan_catalog"]["collections"][0]
    assert collection["channels"] == ["young_modulus"]
    assert collection["dynamic_channels"] == ["loss_modulus", "loss_tangent", "storage_modulus", "young_modulus"]
    assert collection["frequencies_hz"] == [10.]
    assert collection["n_processed"] == 1
    np.testing.assert_array_equal(active.obsm["spatial_registered"], [[120, 230]])
    active.obsm["spatial_registered"][0] = [300, 400]
    activate_run(store, "original")
    restored = store.sdata.tables["mech"]
    np.testing.assert_allclose(restored.X, [[111, 2e-9]])
    np.testing.assert_array_equal(restored.obsm["spatial_registered"], [[300, 400]])


def test_managed_curve_preserves_parse_failure_and_closes_failed_reads(tmp_path, monkeypatch):
    import zarr
    from mechscape._paths import ensure_tools_on_path
    from mechscape.application.processing.curve_workflow import _write_normalized

    from mechscape._backends.afm_microrheology.io import FileMetadata, ForceCurveData
    metadata = FileMetadata(str(tmp_path / "raw.jpk-force-map"), "raw", .1, 1e-8, 0, 0, 1e-5, 1e-5, 1, 1, 1, 1)
    curve = ForceCurveData(24, 24, 0, 0)
    curve.parse_error = "Invalid acquisition channel"
    path = tmp_path / "24"
    _write_normalized(path, metadata, [curve])
    _, restored = normalized_curve(path, 24)
    assert restored.parse_error == curve.parse_error
    closed = []
    original_close = zarr.ZipStore.close
    def close(store):
        closed.append(store)
        original_close(store)
    monkeypatch.setattr(zarr.ZipStore, "close", close)
    with pytest.raises(ValueError, match="not available"):
        normalized_curve(path, 0)
    assert closed


def test_managed_curve_write_failure_removes_partial_staging(tmp_path, monkeypatch):
    import zarr
    from mechscape._paths import ensure_tools_on_path
    from mechscape.application.processing.curve_workflow import _write_normalized

    from mechscape._backends.afm_microrheology.io import FileMetadata, ForceCurveData
    metadata = FileMetadata(str(tmp_path / "raw.jpk-force-map"), "raw", .1, 1e-8, 0, 0, 1e-5, 1e-5, 1, 1, 1, 1)
    def fail(*args, **kwargs):
        raise OSError("Disk full")
    monkeypatch.setattr(zarr.hierarchy.Group, "create_dataset", fail)
    with pytest.raises(OSError, match="Disk full"):
        _write_normalized(tmp_path / "24", metadata, [ForceCurveData(24, 24, 0, 0)])
    assert not list(tmp_path.iterdir())


def test_frequency_only_values_count_as_available():
    from anndata import AnnData
    from mechscape.application.processing.curve_workflow import _sites_with_values
    table = AnnData(X=np.full((3, 2), np.nan))
    table.layers["freq_10"] = np.array([[np.nan, 100.], [np.nan, np.nan], [np.nan, np.nan]])
    table.layers["freq_50"] = np.array([[np.nan, np.nan], [np.nan, 200.], [np.nan, np.nan]])
    np.testing.assert_array_equal(_sites_with_values(table), [True, True, False])


def test_parity_preserves_duplicate_columns_and_checks_missingness(tmp_path):
    from mechscape.science.curves.jpk_parity import compare_jpk_tables
    reference, predicted = tmp_path / "ref.tsv", tmp_path / "actual.tsv"
    reference.write_text("file\tindex\tE [Pa]\tE [Pa]\tPhase [deg]\na\t3\t100\t200\t30\n")
    predicted.write_text("file\tindex\tE [Pa]\tE [Pa]\tPhase [deg]\na\t3\t100.5\t199\t30.5\n")
    assert compare_jpk_tables(reference, predicted)["status"] == "equivalent"
    predicted.write_text("file\tindex\tE [Pa]\tE [Pa]\tPhase [deg]\na\t3\t100\t\t30\n")
    assert compare_jpk_tables(reference, predicted)["status"] == "failed"


def test_managed_raw_is_omitted_only_from_compact_snapshots(tmp_path):
    from mechscape.io.snapshot import create_snapshot, extract_snapshot
    path = tmp_path / "source.mscape.zarr"
    raw = path / "preprocessing/raw/hash/3.zip"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"retained Zarr")
    recipe = path / "preprocessing/recipes/hash.json"
    recipe.parent.mkdir(parents=True)
    recipe.write_text("{}")
    store = SimpleNamespace(path=path, sample_id="sample", sdata=SimpleNamespace(tables={}))
    compact = create_snapshot(store, tmp_path / "compact", compact=True)
    complete = create_snapshot(store, tmp_path / "complete", compact=False)
    with ZipFile(compact) as archive:
        assert not any("preprocessing/raw/" in name for name in archive.namelist())
        assert any("preprocessing/recipes/" in name for name in archive.namelist())
    restored = extract_snapshot(complete, tmp_path / "restored.mscape-project")
    assert (restored / "preprocessing/raw/hash/3.zip").read_bytes() == b"retained Zarr"


@pytest.mark.parametrize("parameters", [{"range_min": .8, "range_max": .2}, {"tip_parameter": -1}, {"poisson_ratio": .9}, {"detrend_degree": 3}, {"phase_offset_deg": float("nan")}])
def test_invalid_scientific_parameters_are_rejected(parameters):
    with pytest.raises(ValidationError):
        RecipeNode(id="fit", operation="modulation", label="fit", parameters=parameters)


def test_low_disk_space_fails_before_any_project_writes(tmp_path, monkeypatch):
    from mechscape.preprocess import curve_workflow as workflow
    path = tmp_path / "raw.jpk-force-map"
    path.write_bytes(b"read-only source")
    monkeypatch.setattr(workflow, "selected_acquisitions", lambda *_: [SimpleNamespace(id="scan", raw_path=path, grid_x=1, grid_y=1)])
    monkeypatch.setattr(workflow.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    store = SimpleNamespace(path=tmp_path, manifest={})
    with pytest.raises(ValueError, match="disk space"):
        run_batch(store, tmp_path, native_recipe(), retention="managed")
    assert not (tmp_path / "preprocessing").exists()
    assert path.read_bytes() == b"read-only source"


def test_vendor_loader_preserves_nonzero_curve_indices():
    from mechscape._paths import ensure_tools_on_path

    from mechscape._backends.afm_microrheology.io import JPKForceMapLoader
    from unittest.mock import MagicMock
    archive = MagicMock()
    archive.namelist.return_value = ["index/24/header.properties", "index/99/header.properties"]
    loader = JPKForceMapLoader()
    loader._load_curve = lambda archive, index, *args: SimpleNamespace(curve_index=index)
    curves = loader._load_all_curves(archive, SimpleNamespace(total_curves=76))
    assert [curve.curve_index for curve in curves] == [24, 99]


def test_api_preview_and_stale_hash_are_enforced(tmp_path):
    from fastapi.testclient import TestClient
    from mechscape.api.app import create_app
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        recipe = client.get("/preprocessing/recipes/default").json()
        valid = client.post("/preprocessing/recipes/validate", json=recipe)
        assert valid.status_code == 200
        assert valid.json()["blockers"] == []
        body = {"source_folder": str(tmp_path), "sample_id": "sample", "tiling_folder": str(tmp_path), "base_dir": str(tmp_path), "preprocessing_recipe": recipe, "preview_recipe_hash": "stale"}
        response = client.post("/imports", json=body)
        assert response.status_code == 400
        assert "Preview" in response.json()["detail"]


def test_preprocessing_runs_returns_404_for_missing_project(tmp_path):
    from fastapi.testclient import TestClient
    from mechscape.api.app import _key, create_app

    missing = tmp_path / "missing.mscape.zarr"
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        response = client.get(f"/projects/{_key(missing)}/preprocessing/runs")

    assert response.status_code == 404
    assert "no store" in response.json()["detail"]
