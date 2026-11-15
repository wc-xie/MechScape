from types import SimpleNamespace

import numpy as np
import pytest

from mechscape.preprocess.curve_engine import _execute, _geometry, trace
from mechscape.preprocess.recipes import native_recipe


def node(operation, version="1.1.0"):
    return next(item for item in native_recipe(version).nodes if item.operation == operation)


def segment(height, force, style="extend", time=None):
    return {"id": 1, "style": style, "height": height, "force": force, "deflection": force / .1,
            "time": np.linspace(0, 1, len(force)) if time is None else time, "frequency": None}


def test_trace_keeps_exact_key_sample_with_bounded_decimation():
    x = np.arange(2053)
    omitted = next(i for i in range(1, len(x) - 1) if i not in np.linspace(0, len(x) - 1, 1000).astype(int))
    y = np.ones_like(x, dtype=float)
    y[omitted] = -4
    annotation = {"kind": "point", "label": "Minimum", "x": omitted, "y": -4}
    plot = trace("Test", x, y, fitted=np.zeros_like(y), annotations=[annotation], key_indices=[omitted])
    assert len(plot["x"]) <= 1000
    assert plot["y"][plot["x"].index(omitted)] == -4
    assert plot["residual"][plot["x"].index(omitted)] == -4
    assert plot["annotations"] == [annotation]
    assert "annotations" not in trace("Old", x, y)


@pytest.mark.parametrize("absolute", [False, True])
def test_baseline_annotations_use_actual_range_and_uncorrected_tilt(absolute):
    x = np.linspace(8e-6, 2e-6, 100)
    y = 2e-5 * x + 3e-10
    y[60:] += np.linspace(0, 2e-9, 40)
    original = y.copy()
    selected = node("baseline")
    if absolute:
        selected.parameters.update(range_type="absolute", range_min=6e-6, range_max=7e-6)
        mask = (x >= 6e-6) & (x <= 7e-6)
    else:
        mask = np.arange(len(x)) < 15
    context = {"spring_constant": .1, "segments": [segment(x, y)]}
    corrected, metrics, plots = _execute(selected, context)
    assert metrics["baseline_slope_n_m"] == pytest.approx(2e-5)
    assert metrics["baseline_offset_n"] == pytest.approx(3e-10)
    window, tilt = plots[0]["annotations"]
    assert window == {"kind": "range", "label": "Baseline range", "x_start": float(x[mask].min()), "x_end": float(x[mask].max())}
    assert tilt["value"] == metrics["baseline_slope_n_m"] and tilt["unit"] == "N/m"
    assert tilt["y_start"] == pytest.approx(2e-5 * window["x_start"] + 3e-10)
    np.testing.assert_array_equal(plots[0]["y"], original)
    np.testing.assert_allclose(plots[0]["residual"], corrected["segments"][0]["force"], atol=1e-24)
    assert len(plots[1]["x"]) == mask.sum()
    assert plots[2]["annotations"][1]["y_start"] == 0


def test_detected_contact_marker_and_threshold_match_metrics():
    x = np.linspace(8e-6, 2e-6, 101)
    y = np.zeros_like(x)
    y[30:] = np.linspace(1e-10, 1e-9, 71)
    context = {"spring_constant": .1, "segments": [segment(x, y)]}
    _, metrics, plots = _execute(node("contact"), context)
    point, window, threshold = plots[0]["annotations"]
    assert point["x"] == metrics["contact_point_m"] == x[30]
    assert point["y"] == metrics["contact_force_n"] == y[30]
    assert window["x_start"] == float(x[:15].min())
    assert threshold["y_start"] == threshold["y_end"] == metrics["threshold_n"]


def test_joint_contact_marker_is_fitted_baseline_at_zero_indentation():
    selected = node("joint_elasticity", "1.2.0")
    coefficient, power = _geometry(selected.parameters)
    tip = np.linspace(10e-6, 6e-6, 800)
    force = 2e-10 + coefficient * 2000 * np.maximum(8e-6 - tip, 0) ** power
    context = {"spring_constant": .1, "segments": [segment(tip - force / .1, force)]}
    _, metrics, plots = _execute(selected, context)
    point, window = plots[0]["annotations"]
    assert point["label"] == "Fitted contact" and point["x"] == 0
    assert point["y"] == metrics["force_baseline_n"] == pytest.approx(2e-10)
    assert window["x_start"] < 0 < window["x_end"]
    assert metrics["young_modulus"] == pytest.approx(2000, rel=1e-6)


def test_fixed_contact_annotation_keeps_measured_force_and_exact_fit_range():
    selected = node("elasticity")
    coefficient, power = _geometry(selected.parameters)
    indentation = np.linspace(0, 2e-6, 200)
    force = coefficient * 1200 * indentation ** power
    context = {"spring_constant": .1, "contact": {"height": 0, "deflection": 0},
               "segments": [segment(-indentation - force / .1, force)]}
    _, metrics, plots = _execute(selected, context)
    point, window = plots[0]["annotations"]
    assert point["x"] == 0 and point["y"] == 0 and point["label"] == "Detected contact"
    assert window["x_start"] == plots[0]["x"][0] > point["x"]
    assert metrics["young_modulus"] == pytest.approx(1200, rel=1e-10)


def test_adhesion_minimum_and_span_are_not_approximated_by_preview_samples():
    t = np.linspace(0, 1, 2053)
    omitted = next(i for i in range(1, len(t) - 205) if i not in np.linspace(0, len(t) - 1, 1000).astype(int))
    force = np.full_like(t, 3e-9)
    force[omitted] = -2e-9
    context = {"spring_constant": .1, "segments": [segment(np.zeros_like(t), force, "retract", t)]}
    _, metrics, plots = _execute(node("adhesion"), context)
    point, reference, span, window = plots[0]["annotations"]
    assert point["x"] == metrics["minimum_time_s"] == t[omitted]
    assert point["y"] == metrics["minimum_force_n"] == -2e-9
    assert reference["y_start"] == reference["y_end"] == 3e-9
    assert span["y_end"] - span["y_start"] == metrics["adhesion"] == pytest.approx(5e-9)
    assert span["unit"] == "N" and span["value"] == metrics["adhesion"]
    assert window["x_start"] == t[-205]
    assert t[omitted] in plots[0]["x"] and len(plots[0]["x"]) <= 1000


def test_pause_marker_uses_selected_time_origin_and_fitted_response():
    selected = next(item for item in native_recipe().nodes if item.id == "relaxation")
    selected.parameters.update(range_min=.2, range_max=.8)
    t = np.linspace(.3, 1.3, 1001)
    force = 1e-9 + 2e-9 * np.exp(-(t - .3) / .15)
    pause = segment(np.zeros_like(t), force, "pause", t)
    pause["control_mode"] = "constant_height"
    _, metrics, plots = _execute(selected, {"spring_constant": .1, "segments": [pause]})
    window, point = plots[0]["annotations"]
    fit = metrics["pause_1"]
    assert point["x"] == pytest.approx(t[200] + fit["time_constant_s"])
    assert point["y"] == pytest.approx(fit["baseline"] + fit["amplitude"] / np.e)
    assert point["value"] == fit["time_constant_s"] and point["unit"] == "s"
    assert window["x_start"] == t[200] and window["x_end"] == t[799]
    assert "annotations" not in plots[1]


def test_preview_endpoint_serializes_exact_annotations_without_source_writes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from mechscape.preprocess import curve_workflow
    from mechscape.server.app import create_app
    path = tmp_path / "raw.jpk-force-map"
    path.write_bytes(b"read-only fixture")
    selected = node("joint_elasticity", "1.2.0")
    coefficient, power = _geometry(selected.parameters)
    tip = np.linspace(10e-6, 6e-6, 800)
    force = 2e-10 + coefficient * 2000 * np.maximum(8e-6 - tip, 0) ** power
    s = SimpleNamespace(segment_id=1, segment_type="extend", num_points=800, time=np.linspace(0, 1, 800),
        height=tip - force / .1, vdeflection=force / .1, modulation_frequency=None)
    curve = SimpleNamespace(curve_index=0, position_index=0, segments=[s])
    metadata = SimpleNamespace(spring_constant=.1, deflection_sensitivity=1e-8)
    acquisition = SimpleNamespace(id="fixture", raw_path=path, grid_x=1, grid_y=1)
    monkeypatch.setattr(curve_workflow, "selected_acquisitions", lambda *args: [acquisition])
    monkeypatch.setattr(curve_workflow, "acquisition_curve_count", lambda *args: 1)
    monkeypatch.setattr(curve_workflow, "iter_curves", lambda *args: iter([(metadata, curve)]))
    with TestClient(create_app(token="test")) as client:
        client.headers["Authorization"] = "Bearer test"
        response = client.post("/preprocessing/preview", json={"source_folder": str(tmp_path), "recipe": native_recipe("1.2.0").model_dump()})
    assert response.status_code == 200, response.text
    result = response.json()["examples"][0]["result"]
    joint = next(item for item in result["nodes"] if item.get("operation") == "joint_elasticity")
    point = joint["plots"][0]["annotations"][0]
    assert point["kind"] == "point" and point["x"] == 0
    assert point["y"] == joint["metrics"]["force_baseline_n"]
    assert path.read_bytes() == b"read-only fixture"
