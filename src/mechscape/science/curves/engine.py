"""Pure per-curve DAG execution; preview and batch use the same operations."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
from scipy.optimize import least_squares

from mechscape.models.recipes import PreprocessRecipe, RecipeNode, recipe_issues
from mechscape.science.curves.joint_fitting import joint_elasticity, pause_quality, profiled_exponential
from mechscape.science.curves.pause_models import MODEL_LABELS, fit_pause_model

ENGINE_VERSION = "1.3.0"


def clean(value):
    if isinstance(value, dict):
        return {str(key): clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [clean(item) for item in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, np.integer):
        return int(value)
    return value


def trace(name, x, y, *, x_unit="s", y_unit="N", fitted=None, annotations=None, key_indices=()):
    keys = np.asarray(key_indices, dtype=int)
    keys = np.unique(keys[(keys >= 0) & (keys < len(x))])
    indices = np.unique(np.concatenate([keys, np.linspace(0, len(x) - 1, min(len(x), 1000 - len(keys))).astype(int)]))
    result = {"name": name, "x": np.asarray(x)[indices], "y": np.asarray(y)[indices], "x_unit": x_unit, "y_unit": y_unit}
    if fitted is not None:
        result.update(fitted=np.asarray(fitted)[indices], residual=(np.asarray(y) - fitted)[indices])
    if annotations:
        result["annotations"] = annotations
    return clean(result)


def range_annotation(label, x):
    return {"kind": "range", "label": label, "x_start": float(np.min(x)), "x_end": float(np.max(x))}


def line_annotation(label, x_start, y_start, x_end, y_end, **detail):
    return {"kind": "line", "label": label, "x_start": x_start, "y_start": y_start,
            "x_end": x_end, "y_end": y_end, **detail}


def _segments(context, node):
    items = [segment for segment in context["segments"] if node.segment == "all" or segment["style"] == node.segment]
    if node.ordinal is not None:
        items = items[node.ordinal:node.ordinal + 1]
    mode = node.parameters.get("pause_mode")
    if mode:
        items = [segment for segment in items if segment.get("control_mode", "unknown") == mode or
                 (segment.get("control_mode", "unknown") == "unknown" and node.parameters.get("allow_unknown_mode"))]
    if not items:
        raise ValueError(f"No matching {mode or node.segment} segment ({node.ordinal}); check pause control metadata" if mode else f"No matching {node.segment} segment ({node.ordinal})")
    return items


def _range(segment, node, channel="time"):
    p = node.parameters
    n = len(segment[channel])
    if p.get("range_type", "percentage") == "percentage":
        low, high = float(p.get("range_min", 0)), float(p.get("range_max", 1))
        if not 0 <= low < high <= 1:
            raise ValueError("Invalid fractional range")
        mask = np.zeros(n, dtype=bool)
        mask[int(low * n):max(int(low * n) + 1, int(high * n))] = True
    else:
        low, high = p.get("range_min"), p.get("range_max")
        x = segment[channel]
        mask = (x >= (low if low is not None else -np.inf)) & (x <= (high if high is not None else np.inf))
    if mask.sum() < 5:
        raise ValueError("At least five samples are required in the selected range")
    return mask


def _geometry(p):
    geometry = p.get("geometry", "sphere")
    parameter = float(p.get("tip_parameter", 1e-5))
    nu = float(p.get("poisson_ratio", 0.5))
    if geometry == "sphere":
        return 4 / 3 * np.sqrt(parameter) / (1 - nu ** 2), 1.5
    if geometry == "cone":
        return 2 / np.pi * np.tan(parameter) / (1 - nu ** 2), 2.0
    if geometry == "flat":
        return 2 * parameter / (1 - nu ** 2), 1.0
    raise ValueError(f"Unverified geometry: {geometry}")


def _execute(node, context, cancelled=lambda: False):
    p = node.parameters
    metrics, plots = {}, []
    if node.operation == "calibrate":
        original_sensitivity = context["sensitivity"]
        k = float(p.get("spring_constant") or context["spring_constant"])
        sensitivity = float(p.get("deflection_sensitivity") or original_sensitivity)
        if not np.isfinite(k) or not np.isfinite(sensitivity) or k <= 0 or sensitivity <= 0:
            raise ValueError("Positive spring constant and deflection sensitivity are required")
        factor = sensitivity / original_sensitivity if original_sensitivity > 0 else sensitivity
        for segment in context["segments"]:
            segment["deflection"] = segment["deflection"] * factor
            segment["force"] = segment["deflection"] * k
        context.update(spring_constant=k, sensitivity=sensitivity)
        metrics = {"spring_constant_n_m": k, "deflection_sensitivity_m_v": sensitivity}
    elif node.operation == "baseline":
        selected = _segments(context, node)[0]
        mask = _range(selected, node, "height")
        x, y = selected["height"], selected["force"]
        slope, intercept = np.polyfit(x[mask], y[mask], 1)
        for segment in context["segments"]:
            segment["force"] = segment["force"] - slope * segment["height"] - intercept
            segment["deflection"] = segment["force"] / context["spring_constant"]
        metrics = {"baseline_offset_n": intercept, "baseline_slope_n_m": slope}
        window = range_annotation("Baseline range", x[mask])
        fitted = slope * x + intercept
        tilt = line_annotation("Baseline tilt", window["x_start"], slope * window["x_start"] + intercept,
                               window["x_end"], slope * window["x_end"] + intercept, value=slope, unit="N/m")
        plots = [trace("Baseline fit (uncorrected)", x, y, fitted=fitted, x_unit="m", annotations=[window, tilt],
                       key_indices=np.flatnonzero(mask)[[0, -1]]),
                 trace("Baseline range close-up", x[mask], y[mask], fitted=fitted[mask], x_unit="m", annotations=[window, tilt]),
                 trace("Baseline corrected", x, selected["force"], x_unit="m", annotations=[window,
                       line_annotation("Zero force", float(x.min()), 0, float(x.max()), 0)])]
    elif node.operation == "contact":
        selected = _segments(context, node)[0]
        y = selected["force"]
        noise = y[:max(5, int(len(y) * 0.15))]
        threshold = float(np.median(noise) + float(p.get("n_sigma", 3)) * np.std(noise))
        crossing = np.flatnonzero(y > threshold)
        crossing = crossing[crossing >= len(noise)]
        if not len(crossing):
            raise ValueError("No contact detected above the baseline noise")
        i = int(crossing[0])
        context["contact"] = {"height": float(selected["height"][i]), "deflection": float(selected["deflection"][i]), "index": i}
        metrics = {"contact_point_m": selected["height"][i], "contact_force_n": y[i], "threshold_n": threshold}
        x = selected["height"]
        plots = [trace("Contact detection", x, y, x_unit="m", key_indices=[i], annotations=[
            {"kind": "point", "label": "Detected contact", "x": x[i], "y": y[i]},
            range_annotation("Noise window", x[:len(noise)]),
            line_annotation("Contact threshold", float(x.min()), threshold, float(x.max()), threshold)])]
    elif node.operation == "joint_elasticity":
        segment = _segments(context, node)[0]
        mask = _range(segment, node, "height")
        tip_position = segment["height"] + segment["deflection"]
        coefficient, power = _geometry(p)
        metrics, fitted = joint_elasticity(tip_position[mask], segment["force"][mask], coefficient, power, p, cancelled)
        contact_tip, baseline = metrics["contact_tip_position_m"], metrics["force_baseline_n"]
        contact_deflection = baseline / context["spring_constant"]
        context["contact"] = {"height": contact_tip - contact_deflection, "deflection": contact_deflection,
                              "index": int(np.argmin(np.abs(tip_position - contact_tip))), "fit_valid": metrics["fit_valid"]}
        metrics["contact_height_m"] = context["contact"]["height"]
        indentation = contact_tip - tip_position[mask]
        plots = [trace("Joint elasticity", indentation, segment["force"][mask], fitted=fitted, x_unit="m", annotations=[
            {"kind": "point", "label": "Fitted contact", "x": 0, "y": baseline},
            range_annotation("Elastic fit range", indentation)])]
    elif node.operation == "elasticity":
        segment = _segments(context, node)[0]
        cp = context["contact"]
        height, force = segment["height"], segment["force"]
        # JPK height decreases toward the sample; indentation subtracts cantilever deflection.
        indentation = cp["height"] - height - (segment["deflection"] - cp["deflection"])
        mask = _range(segment, node, "height") & (indentation > 0)
        if mask.sum() < 20:
            raise ValueError("Fewer than 20 contact samples")
        coefficient, power = _geometry(p)
        d, f = indentation[mask], force[mask]
        design = coefficient * d ** power
        modulus = max(0, float(np.dot(design, f) / np.dot(design, design)))
        fitted = coefficient * modulus * np.maximum(indentation, 0) ** power
        residual = force[mask] - fitted[mask]
        metrics = {"young_modulus": modulus, "residual_rms_n": float(np.sqrt(np.mean(residual ** 2))),
                   "contact_point_m": cp["height"], "n_contact_samples": int(mask.sum())}
        plots = [trace("Elasticity", indentation[mask], force[mask], fitted=fitted[mask], x_unit="m", annotations=[
            {"kind": "point", "label": "Detected contact", "x": 0, "y": cp["deflection"] * context["spring_constant"]},
            range_annotation("Elastic fit range", indentation[mask])])]
    elif node.operation == "exponential" and p.get("fit_model", "single_exponential") != "single_exponential":
        for index, segment in enumerate(_segments(context, node)):
            mask = _range(segment, node)
            x = segment["time"][mask]
            channel = p.get("channel", "force")
            unit = "m" if channel == "height" else "N"
            response, predicted, markers = fit_pause_model(x, segment[channel][mask], p["fit_model"],
                p.get("fit_options"), p.get("accept_increase", True), p.get("quality"), cancelled)
            response["unit"] = unit
            response["parameter_units"] = {key: unit if value == "response" else value for key, value in response["parameter_units"].items()}
            mode = p.get("pause_mode")
            label = "Creep height" if mode == "constant_force" else "Relaxation force" if mode == "constant_height" else f"Pause {index + 1}"
            if mode:
                held = "force" if mode == "constant_force" else "height"
                response.update(segment_id=segment["id"], control_mode=mode, response_channel=channel,
                    mode_source="recipe_override" if segment.get("control_mode", "unknown") == "unknown" else "acquisition",
                    held_channel=held, held_mean=float(np.mean(segment[held][mask])), held_span=float(np.ptp(segment[held][mask])),
                    held_unit="N" if held == "force" else "m")
            metrics[f"pause_{segment['id']}"] = response
            plots.append(trace(f"{label} · {MODEL_LABELS[p['fit_model']]} · segment {segment['id']}", x, segment[channel][mask],
                fitted=predicted, y_unit=unit, annotations=[range_annotation("Pause fit range", x), *markers]))
            if mode:
                plots.append(trace(f"Held {held} · segment {segment['id']}", x, segment[held][mask], y_unit="N" if held == "force" else "m"))
    elif node.operation == "exponential":
        for index, segment in enumerate(_segments(context, node)):
            mask = _range(segment, node)
            x = segment["time"][mask]
            channel = p.get("channel", "force")
            y = segment[channel][mask]
            t = x - x[0]
            scale = max(float(np.ptp(y)), float(np.std(y)), 1e-15)
            low, high = (float(t[1] - t[0]) / 10, max(float(t[-1]) * 100, 1e-6))
            def prediction(parameters):
                return parameters[0] + parameters[1] * np.exp(-t / parameters[2])
            bounds = ([-np.inf, -np.inf if p.get("accept_increase", True) else 0, low], [np.inf, np.inf, high])
            quality = p.get("quality")
            if quality:
                parameters, predicted, relative_se = profiled_exponential(t, y, p.get("accept_increase", True), cancelled)
            else:
                fit = least_squares(lambda pars: (prediction(pars) - y) / scale,
                                    [float(y[-1]), max(float(y[0] - y[-1]), 1e-15), max(float(t[-1]) / 3, low * 2)],
                                    bounds=bounds, x_scale=[scale, scale, max(float(t[-1]), 1e-6)], max_nfev=1500)
                if not fit.success:
                    raise ValueError(f"Pause fit failed: {fit.message}")
                parameters, predicted = fit.x, prediction(fit.x)
            key = f"pause_{segment['id']}"
            annotations = [range_annotation("Pause fit range", x)]
            if parameters[2] <= t[-1]:
                annotations.append({"kind": "point", "label": "Time constant", "x": x[0] + parameters[2],
                                    "y": parameters[0] + parameters[1] / np.e, "value": parameters[2], "unit": "s"})
            metrics[key] = {"baseline": parameters[0], "amplitude": parameters[1], "decay_time_s": parameters[2],
                            "residual_rms": np.sqrt(np.mean((predicted - y) ** 2)), "unit": "m" if channel == "height" else "N"}
            if quality:
                metrics[key].update(pause_quality(t, y, predicted, parameters, relative_se, quality))
            mode = p.get("pause_mode")
            if mode:
                held = "force" if mode == "constant_force" else "height"
                label = "Creep height" if mode == "constant_force" else "Relaxation force"
                metrics[key].update(segment_id=segment["id"], control_mode=mode, response_channel=channel,
                                    mode_source="recipe_override" if segment.get("control_mode", "unknown") == "unknown" else "acquisition",
                                    time_constant_s=parameters[2], time_constant_kind="creep_retardation" if mode == "constant_force" else "force_relaxation",
                                    held_channel=held, held_mean=float(np.mean(segment[held][mask])),
                                    held_span=float(np.ptp(segment[held][mask])), held_unit="N" if held == "force" else "m")
                plots.append(trace(f"{label} · segment {segment['id']}", x, y, fitted=predicted, y_unit="m" if channel == "height" else "N", annotations=annotations))
                plots.append(trace(f"Held {held} · segment {segment['id']}", x, segment[held][mask], y_unit="N" if held == "force" else "m"))
            else:
                plots.append(trace(f"Pause {index + 1}", x, y, fitted=predicted, y_unit="m" if channel == "height" else "N", annotations=annotations))
    elif node.operation == "modulation":
        coefficient, power = _geometry(p)
        cp = context["contact"]
        if cp.get("fit_valid") is False:
            raise ValueError("Joint contact fit requires review before computing dynamic moduli")
        for segment in _segments(context, node):
            frequency = segment["frequency"]
            if not frequency or frequency <= 0:
                raise ValueError("Modulation frequency is missing")
            mask = _range(segment, node)
            t = segment["time"][mask]
            indentation = cp["height"] - segment["height"] - (segment["deflection"] - cp["deflection"])
            mean = float(np.mean(indentation[mask]))
            if mean <= 0:
                raise ValueError("Mean modulation indentation must be positive")
            omega = 2 * np.pi * frequency
            degree = int(p.get("detrend_degree", 1))
            if not 0 <= degree <= 2:
                raise ValueError("Detrend degree must be 0, 1, or 2")
            design = np.column_stack([np.sin(omega * t), np.cos(omega * t), *[(t - t.mean()) ** i for i in range(degree + 1)]])
            def sine(values):
                coefficients = np.linalg.lstsq(design, values[mask], rcond=None)[0]
                return float(np.hypot(*coefficients[:2])), float(np.degrees(np.arctan2(coefficients[1], coefficients[0]))), design @ coefficients
            force_amp, force_phase, prediction = sine(segment["force"])
            indent_amp, indent_phase, _ = sine(indentation)
            if indent_amp <= 1e-15:
                raise ValueError("Indentation amplitude is too small")
            phase = ((force_phase - indent_phase - float(p.get("phase_offset_deg", 0)) + 180) % 360) - 180
            modulus = force_amp / indent_amp / (coefficient * power * mean ** (power - 1))
            radians = np.radians(phase)
            metrics[f"frequency_{frequency:g}"] = {"frequency_hz": frequency, "young_modulus": modulus,
                "storage_modulus": modulus * np.cos(radians), "loss_modulus": modulus * np.sin(radians),
                "loss_tangent": np.tan(radians), "force_amplitude_n": force_amp, "force_phase_deg": force_phase,
                "indentation_amplitude_m": indent_amp, "indentation_phase_deg": indent_phase, "indentation_mean_m": mean,
                "phase_delta_deg": phase, "residual_rms_n": np.sqrt(np.mean((segment["force"][mask] - prediction) ** 2))}
            plots.append(trace(f"Modulation {frequency:g} Hz", t, segment["force"][mask], fitted=prediction,
                               annotations=[range_annotation("Sweep fit range", t)]))
    elif node.operation == "adhesion":
        segment = _segments(context, node)[-1]
        mask = _range(segment, node)
        force = segment["force"][mask]
        t = segment["time"][mask]
        minimum = int(np.argmin(force))
        tail_count = max(5, len(force) // 10)
        reference = float(np.median(force[-tail_count:]))
        metrics = {"adhesion": max(0.0, float(reference - force[minimum])),
                   "minimum_force_n": force[minimum], "minimum_time_s": t[minimum]}
        plots = [trace("Adhesion", t, force, key_indices=[minimum], annotations=[
            {"kind": "point", "label": "Adhesion minimum", "x": t[minimum], "y": force[minimum]},
            line_annotation("Tail reference", float(t.min()), reference, float(t.max()), reference),
            line_annotation("Adhesion magnitude", t[minimum], force[minimum], t[minimum], reference,
                            value=metrics["adhesion"], unit="N"),
            range_annotation("Tail window", t[-tail_count:])])]
    else:
        raise ValueError(f"Unsupported operation: {node.operation}")
    return context, clean(metrics), plots


def run_curve(recipe: PreprocessRecipe, metadata, curve, *, preview=False, cancelled=lambda: False):
    issues = recipe_issues(recipe)
    if issues:
        raise ValueError("; ".join(issues))
    if getattr(curve, "parse_error", None):
        result = {"curve_index": curve.curve_index, "position_index": curve.position_index, "status": "failed", "nodes": [], "qc": [f"Raw curve: {curve.parse_error}"]}
        if recipe.engine_version in {"1.2.0", "1.3.0"}:
            result["qc_status"] = "failed"
        return result
    segments = []
    for segment in curve.segments:
        if segment.vdeflection is None or segment.height is None or segment.time is None:
            continue
        segments.append({"id": segment.segment_id, "style": segment.segment_type,
                         "height": np.asarray(segment.height), "deflection": np.asarray(segment.vdeflection),
                         "time": np.asarray(segment.time), "frequency": segment.modulation_frequency,
                         "control_mode": getattr(segment, "control_mode", "unknown")})
    context = {"segments": segments, "spring_constant": metadata.spring_constant, "sensitivity": metadata.deflection_sensitivity}
    values = {}
    records = []
    incoming = {node.id: [edge.source for edge in recipe.edges if edge.target == node.id] for node in recipe.nodes}
    pending = list(recipe.nodes)
    while pending:
        ready = next(node for node in pending if set(incoming[node.id]) <= values.keys())
        pending.remove(ready)
        if cancelled():
            raise InterruptedError("Curve processing cancelled")
        parents = incoming[ready.id]
        if ready.operation == "source":
            values[ready.id] = context
            if preview:
                raw = [trace(f"{s['style']} {s['id']}", s["time"], s["deflection"], y_unit="m" if metadata.deflection_sensitivity > 0 else "V") for s in segments]
                records.append({"node_id": ready.id, "label": ready.label, "status": "done", "metrics": {}, "plots": raw})
            continue
        if ready.operation == "results":
            values[ready.id] = {}
            continue
        if any(values[parent].get("error") for parent in parents):
            values[ready.id] = {"error": "Upstream operation failed"}
            records.append({"node_id": ready.id, "label": ready.label, "status": "skipped", "error": "Upstream operation failed", "metrics": {}, "plots": []})
            continue
        local = copy.deepcopy(values[parents[0]])
        try:
            local, metrics, plots = _execute(ready, local, cancelled)
            values[ready.id] = local
            record = {"node_id": ready.id, "label": ready.label, "operation": ready.operation, "status": "done", "metrics": metrics, "plots": plots if preview else []}
            warnings = list(metrics.get("fit_warnings", []))
            for key, value in metrics.items():
                if isinstance(value, dict):
                    warnings.extend(f"{key}: {warning}" for warning in value.get("fit_warnings", []))
            if warnings:
                record["warnings"] = warnings
            records.append(record)
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
            values[ready.id] = {"error": str(exc)}
            records.append({"node_id": ready.id, "label": ready.label, "operation": ready.operation, "status": "failed", "error": str(exc), "metrics": {}, "plots": []})
    failures = [record for record in records if record["status"] in {"failed", "skipped"}]
    result = {"curve_index": curve.curve_index, "position_index": curve.position_index,
            "status": "failed" if failures else "done", "nodes": records,
            "qc": [f"{item['label']}: {item['error']}" for item in failures]}
    if recipe.engine_version in {"1.2.0", "1.3.0"}:
        warnings = [f"{item['label']}: {warning}" for item in records for warning in item.get("warnings", [])]
        result["qc"].extend(warnings)
        result["qc_status"] = "failed" if failures else "review_required" if warnings else "accepted"
    return result
