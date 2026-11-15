from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from mechscape.science.curves.engine import _execute, run_curve
from mechscape.science.curves.pause_models import fit_pause_model
from mechscape.models.recipes import PauseFitOptions, PreprocessRecipe, RecipeEdge, RecipeNode, native_recipe


MODELS = ["double_exponential", "stretched_exponential", "power_law"]


def response(t, model, scale, sign=1):
    if model == "double_exponential":
        return scale * (1 + sign * (2 * np.exp(-t / .04) + np.exp(-t / .3)))
    if model == "stretched_exponential":
        return scale * (1 + sign * 2 * np.exp(-(t / .12) ** .6))
    return scale * (1 + sign * 2 * (1 + t / .02) ** (-.45))


def recipe(model, branch="relaxation"):
    value = native_recipe("1.3.0")
    value.nodes = [n for n in value.nodes if n.id in {"source", "calibrate", branch, "results"}]
    value.edges = [RecipeEdge(source=a, target=b) for a, b in [("source", "calibrate"), ("calibrate", branch), (branch, "results")]]
    value.nodes[2].parameters.update(fit_model=model, fit_options={"power_time_reference_s": .02})
    return PreprocessRecipe.model_validate(value.model_dump())


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("scale", [1e-9, 1e-6])
@pytest.mark.parametrize("sign", [1, -1])
def test_models_recover_analytic_si_parameters_and_signed_responses(model, scale, sign):
    t = np.linspace(0, 1, 400)
    y = response(t, model, scale, sign)
    metrics, fitted, markers = fit_pause_model(t + 7, y, model, {"power_time_reference_s": .02})
    np.testing.assert_allclose(fitted, y, rtol=1e-6, atol=scale * 1e-7)
    assert metrics["baseline"] == pytest.approx(scale, rel=1e-6)
    assert metrics["fit_model"] == model
    assert metrics["fit_valid"] and metrics["fit_warnings"] == []
    assert metrics["fit_time_origin_s"] == 7
    assert metrics["r_squared"] > .999999
    if model == "double_exponential":
        assert metrics["tau_fast_s"] == pytest.approx(.04, rel=1e-6)
        assert metrics["tau_slow_s"] == pytest.approx(.3, rel=1e-6)
        assert metrics["amplitude_fast"] == pytest.approx(sign * 2 * scale, rel=1e-6)
        assert metrics["amplitude_slow"] == pytest.approx(sign * scale, rel=1e-6)
        assert "time_constant_s" not in metrics
        assert [point["x"] for point in markers] == pytest.approx([7.04, 7.3])
    elif model == "stretched_exponential":
        assert metrics["time_constant_s"] == pytest.approx(.12, rel=1e-6)
        assert metrics["beta"] == pytest.approx(.6, rel=1e-6)
        assert markers[0]["x"] == pytest.approx(7.12, rel=1e-6)
        assert markers[0]["y"] == pytest.approx(scale + sign * 2 * scale / np.e, rel=1e-6)
    else:
        assert metrics["alpha"] == pytest.approx(.45, rel=1e-6)
        assert metrics["power_time_reference_s"] == .02
        assert "time_constant_s" not in metrics and markers == []


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("branch,mode,channel,unit,scale", [
    ("creep", "constant_force", "height", "m", 1e-6),
    ("relaxation", "constant_height", "force", "N", 1e-9),
])
def test_models_integrate_with_both_controls_units_and_preview(branch, mode, channel, unit, scale, model):
    t = np.linspace(0, 1, 300)
    y = response(t, model, scale)
    context = {"segments": [{"id": 5, "style": "pause", "time": t + 2, "control_mode": mode,
        "height": y if channel == "height" else np.full_like(t, 1e-6),
        "force": y if channel == "force" else np.full_like(t, 1e-9)}]}
    _, metrics, plots = _execute(recipe(model, branch).nodes[2], context)
    assert metrics["pause_5"]["unit"] == unit
    assert metrics["pause_5"]["response_channel"] == channel
    assert metrics["pause_5"]["control_mode"] == mode
    assert metrics["pause_5"]["parameter_units"]["baseline"] == unit
    assert "annotations" not in plots[1]
    assert len(plots) == 2 and len(plots[0]["x"]) <= 1000
    np.testing.assert_allclose(plots[0]["fitted"], y, rtol=1e-6, atol=scale * 1e-7)
    assert plots[0]["annotations"][0]["x_start"] == 2


@pytest.mark.parametrize("model", MODELS)
def test_flat_response_requires_review_and_amplitude_constraint_is_respected(model):
    t = np.linspace(0, 1, 100)
    metrics, _, _ = fit_pause_model(t, np.full_like(t, 2e-9), model)
    assert not metrics["fit_valid"] and metrics["fit_warnings"]
    assert metrics["r_squared"] is None
    metrics, _, _ = fit_pause_model(t, response(t, model, 1e-9, -1), model, accept_increase=False)
    for name in ["amplitude"] if model != "double_exponential" else ["amplitude_fast", "amplitude_slow"]:
        assert metrics[name] >= 0
    assert not metrics["fit_valid"]


@pytest.mark.parametrize("model", MODELS)
def test_new_models_support_cancellation_and_reject_bad_samples(model):
    t = np.linspace(0, 1, 100)
    with pytest.raises(InterruptedError, match="cancelled"):
        fit_pause_model(t, response(t, model, 1e-9), model, cancelled=lambda: True)
    for times, values in [(t[:24], t[:24]), (t[::-1], t), (t, np.full_like(t, np.nan))]:
        with pytest.raises(ValueError):
            fit_pause_model(times, values, model)


@pytest.mark.parametrize("options", [
    {"tau_min_s": 1, "tau_max_s": .1}, {"tau_min_s": -1}, {"beta_min": 1, "beta_max": .8},
    {"beta_max": 2}, {"alpha_min": .5, "alpha_max": .1}, {"power_time_reference_s": 0}, {"alpha_max": float("nan")},
])
def test_model_options_reject_invalid_bounds(options):
    with pytest.raises(ValidationError):
        PauseFitOptions.model_validate(options)


def test_bounds_missing_model_and_recipe_compatibility():
    with pytest.raises(ValueError, match="Unknown pause model"):
        fit_pause_model(np.linspace(0, 1, 100), np.ones(100), "custom_code")
    t = np.linspace(0, 1, 100)
    with pytest.raises(ValueError, match="Resolved minimum"):
        fit_pause_model(t, t, "stretched_exponential", {"tau_min_s": 1000})
    for version in ["1.0.0", "1.1.0", "1.2.0"]:
        payload = recipe("double_exponential").model_dump()
        payload["engine_version"] = version
        with pytest.raises(ValidationError, match="engine 1.3.0"):
            PreprocessRecipe.model_validate(payload)
    assert native_recipe().fingerprint() == "36a1ff2ddecd7d03a610456f1f3cc5ede1fb5faea1b7e21269f238fb58aa312e"
    for version in ["1.1.0", "1.2.0"]:
        for node in native_recipe(version).nodes:
            assert "fit_model" not in node.parameters and "fit_options" not in node.parameters
    selected = recipe("power_law")
    assert PreprocessRecipe.model_validate_json(selected.model_dump_json()).fingerprint() == selected.fingerprint()


def test_additional_models_require_pause_segments_and_cannot_silently_apply_to_single_fit():
    with pytest.raises(ValidationError, match="pause segments"):
        RecipeNode(id="fit", operation="exponential", label="Fit", segment="extend",
                   parameters={"fit_model": "power_law"})
    with pytest.raises(ValidationError, match="apply only"):
        RecipeNode(id="fit", operation="exponential", label="Fit", segment="pause",
                   parameters={"fit_options": {"tau_min_s": .1}})


def test_cancellation_interrupts_an_active_optimizer():
    checks = 0
    def cancelled():
        nonlocal checks
        checks += 1
        return checks >= 8
    t = np.linspace(0, 1, 400)
    with pytest.raises(InterruptedError, match="cancelled"):
        fit_pause_model(t, response(t, "double_exponential", 1e-9), "double_exponential", cancelled=cancelled)
    assert checks == 8


@pytest.mark.parametrize("model", MODELS)
def test_managed_curve_reopen_preserves_multimodel_fit_and_recipe(model, tmp_path):
    from mechscape._paths import ensure_tools_on_path
    from mechscape.application.processing.curve_workflow import _write_normalized, normalized_curve

    from mechscape._backends.afm_microrheology.io import FileMetadata, ForceCurveData, SegmentData
    t = np.linspace(0, 1, 300)
    metadata = FileMetadata("raw.jpk-force-map", "raw", .1, 1e-8, 0, 0, 1e-5, 1e-5, 1, 1, 1, 2)
    segment = SegmentData(5, "pause", len(t), 1, 0, 0, 0, False, 0, time=t,
        height=np.full_like(t, 2e-6), vdeflection=response(t, model, 1e-9) / .1, control_mode="constant_height")
    curve = ForceCurveData(0, 0, 0, 0, [segment])
    _write_normalized(tmp_path / "0", metadata, [curve])
    restored_metadata, restored = normalized_curve(tmp_path / "0", 0)
    selected = recipe(model)
    saved_recipe = PreprocessRecipe.model_validate_json(selected.model_dump_json())
    original = run_curve(selected, metadata, curve, preview=True)
    assert original["qc_status"] == "accepted"
    assert run_curve(saved_recipe, restored_metadata, restored, preview=True) == original


def test_review_propagates_to_new_engine_and_not_into_jpk_comparison():
    from mechscape.science.curves.jpk_parity import native_comparison_metrics
    t = np.linspace(0, 1, 100)
    curve = SimpleNamespace(curve_index=0, position_index=0, segments=[SimpleNamespace(
        segment_id=5, segment_type="pause", time=t, vdeflection=np.full_like(t, 1e-8), height=np.zeros_like(t),
        modulation_frequency=None, control_mode="constant_height")])
    result = run_curve(recipe("power_law"), SimpleNamespace(spring_constant=.1, deflection_sensitivity=1e-8), curve, preview=True)
    assert result["status"] == "done" and result["qc_status"] == "review_required"
    assert result["qc"] and result["nodes"][-1]["warnings"]
    assert native_comparison_metrics(result) == {}


@pytest.mark.parametrize("model", MODELS)
def test_rest_preview_serializes_models_and_preserves_source_files(model, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from mechscape.preprocess import curve_workflow
    from mechscape.api.app import create_app
    path = tmp_path / "raw.jpk-force-map"
    path.write_bytes(b"read-only fixture")
    t = np.linspace(0, 1, 200)
    curve = SimpleNamespace(curve_index=0, position_index=0, segments=[SimpleNamespace(
        segment_id=5, segment_type="pause", num_points=200, time=t, vdeflection=response(t, model, 1e-9) / .1,
        height=np.zeros_like(t), modulation_frequency=None, control_mode="constant_height")])
    metadata = SimpleNamespace(spring_constant=.1, deflection_sensitivity=1e-8)
    acquisition = SimpleNamespace(id="fixture", raw_path=path, grid_x=1, grid_y=1)
    monkeypatch.setattr(curve_workflow, "selected_acquisitions", lambda *args: [acquisition])
    monkeypatch.setattr(curve_workflow, "acquisition_curve_count", lambda *args: 1)
    monkeypatch.setattr(curve_workflow, "iter_curves", lambda *args: iter([(metadata, curve)]))
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        assert client.get("/preprocessing/recipes/default?engine_version=1.3.0").json() == native_recipe("1.3.0").model_dump()
        response_value = client.post("/preprocessing/preview", json={"source_folder": str(tmp_path), "recipe": recipe(model).model_dump()})
    assert response_value.status_code == 200, response_value.text
    result = response_value.json()["examples"][0]["result"]
    assert result["nodes"][-1]["metrics"]["pause_5"]["fit_model"] == model
    assert result["qc_status"] == "accepted"
    assert path.read_bytes() == b"read-only fixture"
