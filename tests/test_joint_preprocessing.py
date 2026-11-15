from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from mechscape.science.curves.engine import _execute, _geometry, run_curve
from mechscape.science.curves.joint_fitting import profiled_exponential, pause_quality
from mechscape.models.recipes import PreprocessRecipe, RecipeEdge, native_recipe


@pytest.mark.parametrize("geometry,parameter", [("sphere", 5e-6), ("cone", .35), ("flat", 5e-6)])
def test_joint_fit_recovers_modulus_contact_and_baseline_with_si_scaling(geometry, parameter):
    node = next(n for n in native_recipe("1.2.0").nodes if n.operation == "joint_elasticity")
    node.parameters.update(geometry=geometry, tip_parameter=parameter)
    coefficient, power = _geometry(node.parameters)
    modulus, baseline, contact, k = 2300., 2e-10, 9e-6, .08
    tip = np.linspace(contact + 2e-6, contact - 2e-6, 800)
    force = baseline + coefficient * modulus * np.maximum(contact - tip, 0) ** power
    deflection = force / k
    context = {"spring_constant": k, "segments": [{"id": 0, "style": "extend", "height": tip - deflection,
                "deflection": deflection, "force": force, "time": np.arange(len(tip)), "frequency": None}]}
    fitted_context, metrics, plots = _execute(node, context)
    assert metrics["young_modulus"] == pytest.approx(modulus, rel=1e-6)
    assert metrics["force_baseline_n"] == pytest.approx(baseline, abs=1e-16)
    assert metrics["contact_tip_position_m"] == pytest.approx(contact, abs=1e-12)
    assert metrics["fit_valid"]
    cp = fitted_context["contact"]
    np.testing.assert_allclose(cp["height"] + cp["deflection"], contact, atol=1e-12)
    assert plots[0]["x_unit"] == "m"
    assert metrics["residual_rms_n"] < 1e-16


@pytest.mark.parametrize("amplitude", [2e-9, -2e-9])
def test_profiled_pause_fit_recovers_both_amplitude_signs(amplitude):
    t = np.linspace(0, 1, 1025)
    y = 1e-9 + amplitude * np.exp(-t / .06)
    parameters, fitted, relative_se = profiled_exponential(t, y, True)
    assert parameters[2] == pytest.approx(.06, rel=1e-6)
    assert parameters[1] == pytest.approx(amplitude, rel=1e-6)
    quality = pause_quality(t, y, fitted, parameters, relative_se, {"max_relative_tau_se": 1, "min_signal_snr": 3})
    assert quality["fit_valid"]


def test_profiled_pause_respects_native_amplitude_constraint():
    t = np.linspace(0, 1, 1025)
    y = 1e-9 - 2e-9 * np.exp(-t / .06)
    parameters, fitted, relative_se = profiled_exponential(t, y, False)
    assert parameters[1] >= 0
    quality = pause_quality(t, y, fitted, parameters, relative_se, {"max_relative_tau_se": 1, "min_signal_snr": 3})
    assert not quality["fit_valid"]


def test_flat_and_bound_limited_pause_fits_require_review():
    t = np.linspace(0, 1, 1025)
    for y in [np.full_like(t, 2e-9), 2e-9 + t * 1e-9]:
        parameters, fitted, relative_se = profiled_exponential(t, y, True)
        quality = pause_quality(t, y, fitted, parameters, relative_se, {"max_relative_tau_se": 1, "min_signal_snr": 3})
        assert not quality["fit_valid"]
        assert quality["fit_warnings"]


def test_pause_review_is_distinct_from_optimizer_failure_and_keeps_trace():
    recipe = native_recipe("1.2.0")
    recipe.nodes = [n for n in recipe.nodes if n.id in {"source", "calibrate", "relaxation", "results"}]
    recipe.edges = [RecipeEdge(source=a, target=b) for a, b in [("source", "calibrate"), ("calibrate", "relaxation"), ("relaxation", "results")]]
    recipe = PreprocessRecipe.model_validate(recipe.model_dump())
    t = np.linspace(0, 1, 100)
    curve = SimpleNamespace(curve_index=0, position_index=0, segments=[SimpleNamespace(
        segment_id=5, segment_type="pause", time=t, vdeflection=np.full_like(t, 1e-8), height=np.zeros_like(t),
        modulation_frequency=None, control_mode="constant_height")])
    result = run_curve(recipe, SimpleNamespace(spring_constant=.1, deflection_sensitivity=1e-8), curve, preview=True)
    assert result["status"] == "done"
    assert result["qc_status"] == "review_required"
    node = next(n for n in result["nodes"] if n["node_id"] == "relaxation")
    assert node["warnings"] and node["plots"]
    assert not node["metrics"]["pause_5"]["fit_valid"]


def test_legacy_recipes_and_fingerprints_are_unchanged():
    from pathlib import Path
    import json
    assert native_recipe().fingerprint() == "36a1ff2ddecd7d03a610456f1f3cc5ede1fb5faea1b7e21269f238fb58aa312e"
    saved = Path(__file__).resolve().parents[1] / "_validation/preprocessing/kidney-jpk-ground-truth/native_default.recipe.json"
    if saved.exists():
        assert native_recipe().model_dump() == json.loads(saved.read_text())
    for node in native_recipe().nodes:
        assert "quality" not in node.parameters
    joint = native_recipe("1.2.0")
    assert joint.fingerprint() != native_recipe().fingerprint()
    old = joint.model_dump()
    old["engine_version"] = "1.1.0"
    with pytest.raises(ValidationError, match="engine 1.2.0"):
        PreprocessRecipe.model_validate(old)


def test_joint_contact_quality_gates_dynamic_moduli():
    node = next(n for n in native_recipe("1.2.0").nodes if n.id == "modulation")
    with pytest.raises(ValueError, match="requires review"):
        _execute(node, {"contact": {"fit_valid": False}})


def test_raw_parse_failure_has_new_qc_status_without_changing_legacy_record():
    curve = SimpleNamespace(curve_index=0, position_index=0, parse_error="Malformed segment")
    legacy = run_curve(native_recipe(), None, curve)
    assert legacy["status"] == "failed" and "qc_status" not in legacy
    candidate = run_curve(native_recipe("1.2.0"), None, curve)
    assert candidate["qc_status"] == "failed"
    assert candidate["qc"] == ["Raw curve: Malformed segment"]


def test_new_fits_can_cancel_inside_optimizer():
    t = np.linspace(0, 1, 100)
    with pytest.raises(InterruptedError):
        profiled_exponential(t, np.exp(-t / .2), True, cancelled=lambda: True)
    node = next(n for n in native_recipe("1.2.0").nodes if n.id == "elasticity")
    context = {"spring_constant": .1, "segments": [{"id": 0, "style": "extend", "height": -t * 1e-6,
        "deflection": np.zeros_like(t), "force": t * 1e-9, "time": t, "frequency": None}]}
    with pytest.raises(InterruptedError):
        _execute(node, context, cancelled=lambda: True)


def test_api_exposes_new_opt_in_preset_without_changing_default():
    from fastapi.testclient import TestClient
    from mechscape.api.app import create_app
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        assert client.get("/preprocessing/recipes/default").json()["engine_version"] == "1.1.0"
        response = client.get("/preprocessing/recipes/default?engine_version=1.2.0")
        assert response.status_code == 200
        assert response.json() == native_recipe("1.2.0").model_dump()
        assert client.post("/preprocessing/recipes/validate", json=response.json()).json()["blockers"] == []
        assert client.get("/preprocessing/recipes/default?engine_version=invalid").status_code == 422


@pytest.mark.parametrize("engine_version", ["1.2.0", "1.3.0"])
def test_activation_withholds_rejected_fit_and_does_not_inherit_old_dynamic_values(tmp_path, engine_version):
    import json
    import pandas as pd
    from anndata import AnnData
    from mechscape.application.processing.curve_workflow import activate_run, atomic_json
    table = AnnData(X=np.array([[420., 300.], [500., 400.]], dtype="float32"),
        obs=pd.DataFrame({"niche_id": ["n1", "n2"], "acquisition_id": ["scan1", "scan2"], "curve_index": [0, 0]}, index=["n1", "n2"]),
        var=pd.DataFrame({"unit": ["Pa", "Pa"], "source": ["JPK", "JPK"]}, index=["young_modulus", "storage_modulus"]),
        obsm={"spatial_registered": np.array([[10., 20.], [30., 40.]])})
    table.layers["freq_10"] = np.array([[100., 90.], [200., 180.]])
    table.uns["frequency_layers"] = json.dumps({"10": "freq_10"})
    store = SimpleNamespace(path=tmp_path / "data.zarr", sdata=SimpleNamespace(tables={"mech": table}),
        manifest={"scan_catalog": {}}, persist_attrs=lambda: None, add_provenance=lambda *a, **kw: None)
    store.put_table = lambda value: store.sdata.tables.update(mech=value)
    run = "abcdef0123456789"
    directory = store.path / "preprocessing/runs" / run
    atomic_json(directory / "run.json", {"status": "done", "recipe": native_recipe(engine_version).model_dump(),
        "engine_version": engine_version, "retention": "linked", "sources": [{"id": "scan1"}], "completed": 1, "failed": 0, "identity": "test"})
    atomic_json(directory / "curves/scan1-0.json", {"acquisition_id": "scan1", "curve_index": 0, "qc": ["Unidentifiable contact"],
        "nodes": [{"status": "done", "metrics": {"young_modulus": 999., "fit_valid": False}},
                  {"status": "failed", "metrics": {}}]})
    activate_run(store, run)
    active = store.sdata.tables["mech"]
    assert np.isnan(active.X[0, list(active.var_names).index("young_modulus")])
    assert np.isnan(active.layers["freq_10"][0, :2]).all()
    np.testing.assert_array_equal(active.layers["freq_10"][1, :2], [200., 180.])
    assert active.obs.loc["n1", "preprocess_qc"] == "Unidentifiable contact"
    np.testing.assert_array_equal(active.obsm["spatial_registered"], [[10., 20.], [30., 40.]])
