"""Numerical acceptance report for paired JPK exports, including duplicate columns."""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from pathlib import Path
from pathlib import PureWindowsPath


def _table(path):
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    if not rows:
        raise ValueError("Empty results table")
    headers = rows[0]
    records = {}
    for row in rows[1:]:
        if not row:
            continue
        if len(row) != len(headers):
            raise ValueError("Result row does not match the declared columns")
        identity = tuple(row[:2])
        if identity in records:
            raise ValueError("Duplicate curve identity")
        records[identity] = row
    return headers, records


def compare_jpk_tables(reference, predicted):
    headers, expected = _table(reference)
    actual_headers, actual = _table(predicted)
    if headers != actual_headers:
        raise ValueError("Results must retain JPK column order, duplicate names, and units")
    discrepancies = []
    checked = 0
    for key in sorted(set(expected) | set(actual)):
        if key not in expected or key not in actual:
            discrepancies.append({"curve": key, "reason": "Unmatched curve identity"})
            continue
        for index, (left, right) in enumerate(zip(expected[key][2:], actual[key][2:]), start=2):
            if not left and not right:
                continue
            try:
                a, b = float(left), float(right)
            except ValueError:
                if left != right:
                    discrepancies.append({"curve": key, "column": index, "metric": headers[index], "reason": "Missing or non-numeric result differs"})
                continue
            checked += 1
            if not math.isfinite(a) or not math.isfinite(b):
                agrees = math.isnan(a) and math.isnan(b) or a == b
                error = None
            else:
                error = abs(a - b)
                phase = "phase" in headers[index].lower()
                if phase:
                    error = abs((a - b + 180) % 360 - 180)
                agrees = error <= (1.0 if phase else abs(a) * .01 if a else 1e-15)
                if not phase and a * b < 0:
                    agrees = False
            if not agrees:
                discrepancies.append({"curve": key, "column": index, "metric": headers[index], "reference": left, "predicted": right, "absolute_error": error})
        if len(expected[key]) != len(actual[key]):
            discrepancies.append({"curve": key, "reason": "Result column count differs"})
    return {"status": "equivalent" if not discrepancies and checked else "failed", "numeric_values_checked": checked,
            "relative_tolerance": .01, "phase_tolerance_deg": 1, "discrepancies": discrepancies}


@dataclass
class JpkReferenceCurve:
    acquisition: str
    curve_index: int
    position_index: int
    x_m: float | None
    y_m: float | None
    metrics: dict[str, tuple[str, float | None]]
    unitless_missing_columns: tuple[str, ...] = ()


def _number(value):
    if not value.strip():
        return None
    try:
        result = float(value)
    except ValueError as exc:
        raise ValueError(f"Invalid numerical JPK result: {value!r}") from exc
    return result if math.isfinite(result) else None


def read_jpk_reference(path) -> list[JpkReferenceCurve]:
    """Read the two-pause JPK export without pandas' duplicate-column renaming."""
    headers, rows = _table(path)
    if headers[:4] != ["Filename", "Position Index", "X Position", "Y Position"]:
        raise ValueError("Expected JPK curve identity and coordinate columns")
    frequency_indexes = [i for i, name in enumerate(headers) if name == "Oscillation Frequency [Hz]"]
    if not frequency_indexes:
        raise ValueError("JPK reference has no frequency blocks")
    first_frequency = frequency_indexes[0]
    scalar_headers = headers[:first_frequency]
    expected_scalar_headers = [
        "Filename", "Position Index", "X Position", "Y Position",
        "Baseline Offset [N]", "Baseline Slope [N/m]", "Contact Point Offset [m]",
        "Young's Modulus [Pa]", "Contact Point [m]", "Baseline [N]", "ResidualRMS [N]",
        "Baseline Value [m]", "Decay Time [s]", "Amplitude [m]", "Start Time [s]", "Residual RMS [m]",
        "Baseline Value [N]", "Decay Time [s]", "Amplitude [N]", "Start Time [s]", "Residual RMS [N]",
    ]
    if len(scalar_headers) != len(expected_scalar_headers):
        raise ValueError("Expected separate height-creep and force-relaxation pause exports")
    expected_frequency_headers = [
        "Oscillation Frequency [Hz]", "Force Amplitude [N]", "Force Phase [deg]",
        "Indentation Amplitude [m]", "Indentation Phase [deg]", "Indentation Mean [m]",
        "Phase Offset [deg]", "Phase Delta [deg]", "Youngs Modulus [Pa]",
        "Storage Modulus E' [Pa]", "Loss Modulus E'' [Pa]", "Shear Storage G' [Pa]",
        "Shear Loss G'' [Pa]", "Loss Tan", "Drag Correction [Pa]",
    ]
    expected_headers = expected_scalar_headers + expected_frequency_headers * len(frequency_indexes) + [
        "Adhesion [N]", "Minimum Value [N]", "Minimum Position [s]",
    ]
    if len(headers) != len(expected_headers):
        raise ValueError("Unexpected JPK frequency-block layout")
    unitless_missing = []
    for index, (actual, expected) in enumerate(zip(headers, expected_headers)):
        if actual == expected:
            continue
        # JPK removes the unit suffix when an operation produces no result.
        # Accept that layout only for missing cells; never infer units for a value.
        if " [" not in expected or actual != expected.split(" [")[0]:
            raise ValueError(f"Unexpected JPK result column or units: {actual}; expected {expected}")
        if any(_number(row[index]) is not None for row in rows.values()):
            raise ValueError(f"Cannot infer units for populated JPK column: {actual}")
        unitless_missing.append(f"{index}:{actual}")
    headers = expected_headers

    scalar_fields = {
        "baseline/offset": ("Baseline Offset [N]", "N", 0),
        "baseline/slope": ("Baseline Slope [N/m]", "N/m", 0),
        "contact/detected_height": ("Contact Point Offset [m]", "m", 0),
        "elasticity/young_modulus": ("Young's Modulus [Pa]", "Pa", 0),
        "elasticity/residual_rms": ("ResidualRMS [N]", "N", 0),
        "creep/time_constant": ("Decay Time [s]", "s", 0),
        "creep/amplitude": ("Amplitude [m]", "m", 0),
        "creep/residual_rms": ("Residual RMS [m]", "m", 0),
        "relaxation/time_constant": ("Decay Time [s]", "s", 1),
        "relaxation/amplitude": ("Amplitude [N]", "N", 0),
        "relaxation/baseline": ("Baseline Value [N]", "N", 0),
        "relaxation/residual_rms": ("Residual RMS [N]", "N", 0),
    }
    sweep_fields = {
        "young_modulus": ("Youngs Modulus [Pa]", "Pa"),
        "storage_modulus": ("Storage Modulus E' [Pa]", "Pa"),
        "loss_modulus": ("Loss Modulus E'' [Pa]", "Pa"),
        "loss_tangent": ("Loss Tan", "1"),
        "phase_delta": ("Phase Delta [deg]", "deg"),
        "force_amplitude": ("Force Amplitude [N]", "N"),
        "indentation_amplitude": ("Indentation Amplitude [m]", "m"),
    }
    references = []
    seen = set()
    for row in rows.values():
        filename = PureWindowsPath(row[0]).name
        identity = re.fullmatch(r"(.+)_(\d+)\.jpk-force", filename)
        if not identity:
            raise ValueError(f"Cannot match exported curve to a raw map: {filename}")
        acquisition, curve_index = identity[1] + ".jpk-force-map", int(identity[2])
        key = acquisition, curve_index
        if key in seen:
            raise ValueError("Duplicate raw curve identity")
        seen.add(key)
        metrics = {}
        for metric, (header, unit, occurrence) in scalar_fields.items():
            indexes = [i for i, name in enumerate(expected_scalar_headers) if name == header]
            if len(indexes) <= occurrence:
                raise ValueError(f"Missing JPK result column with expected units: {header}")
            metrics[metric] = unit, _number(row[indexes[occurrence]])
        for block, start in enumerate(frequency_indexes):
            end = frequency_indexes[block + 1] if block + 1 < len(frequency_indexes) else headers.index("Adhesion [N]")
            frequency = _number(row[start])
            if frequency is None:
                if any(_number(row[i]) is not None for i in range(start + 1, end)):
                    raise ValueError("Frequency is missing from a populated JPK block")
                continue
            if frequency <= 0:
                raise ValueError("JPK frequency must be positive")
            prefix = f"modulation/{frequency:g}Hz/"
            if prefix + "young_modulus" in metrics:
                raise ValueError("Repeated JPK frequency would merge distinct operations")
            names = headers[start:end]
            for name, (header, unit) in sweep_fields.items():
                if names.count(header) != 1:
                    raise ValueError(f"Missing or ambiguous JPK sweep column: {header}")
                metrics[prefix + name] = unit, _number(row[start + names.index(header)])
        for metric, header, unit in [("adhesion/adhesion", "Adhesion [N]", "N"),
                                     ("adhesion/minimum_force", "Minimum Value [N]", "N"),
                                     ("adhesion/minimum_time", "Minimum Position [s]", "s")]:
            if headers.count(header) != 1:
                raise ValueError(f"Missing or ambiguous JPK result: {header}")
            metrics[metric] = unit, _number(row[headers.index(header)])
        references.append(JpkReferenceCurve(acquisition, curve_index, int(row[1]),
                                            _number(row[2]), _number(row[3]), metrics, tuple(unitless_missing)))
    return references


def native_comparison_metrics(result) -> dict[str, tuple[str, float | None]]:
    """Only expose quantities with shared units and coordinate conventions."""
    values = {}
    fields = {
        "baseline": [("baseline/offset", "baseline_offset_n", "N"), ("baseline/slope", "baseline_slope_n_m", "N/m")],
        "contact": [("contact/detected_height", "contact_point_m", "m")],
        "elasticity": [("elasticity/young_modulus", "young_modulus", "Pa"), ("elasticity/residual_rms", "residual_rms_n", "N")],
        "adhesion": [("adhesion/adhesion", "adhesion", "N"), ("adhesion/minimum_force", "minimum_force_n", "N"),
                     ("adhesion/minimum_time", "minimum_time_s", "s")],
    }
    fields["joint_elasticity"] = fields["elasticity"]
    for node in result["nodes"]:
        if node["status"] != "done":
            continue
        metrics = node["metrics"]
        for key, field, unit in fields.get(node.get("operation"), []):
            if key in values:
                raise ValueError(f"Ambiguous native comparison quantity: {key}")
            values[key] = unit, metrics.get(field)
        if node.get("operation") == "exponential":
            for pause in metrics.values():
                if pause.get("fit_model", "single_exponential") != "single_exponential":
                    continue
                mode = pause.get("control_mode")
                if mode not in {"constant_force", "constant_height"}:
                    continue
                prefix = "creep" if mode == "constant_force" else "relaxation"
                unit = "m" if prefix == "creep" else "N"
                for name, field, units in [("time_constant", "time_constant_s", "s"), ("amplitude", "amplitude", unit),
                                           ("residual_rms", "residual_rms", unit), *([("baseline", "baseline", "N")] if prefix == "relaxation" else [])]:
                    key = f"{prefix}/{name}"
                    if key in values:
                        raise ValueError(f"Ambiguous native pause quantity: {key}")
                    values[key] = units, pause.get(field)
        if node.get("operation") == "modulation":
            for band in metrics.values():
                prefix = f"modulation/{band['frequency_hz']:g}Hz/"
                for name, field, unit in [("young_modulus", "young_modulus", "Pa"), ("storage_modulus", "storage_modulus", "Pa"),
                                           ("loss_modulus", "loss_modulus", "Pa"), ("loss_tangent", "loss_tangent", "1"),
                                           ("phase_delta", "phase_delta_deg", "deg"), ("force_amplitude", "force_amplitude_n", "N"),
                                           ("indentation_amplitude", "indentation_amplitude_m", "m")]:
                    key = prefix + name
                    if key in values:
                        raise ValueError(f"Ambiguous native frequency quantity: {key}")
                    values[key] = unit, band.get(field)
    return values


def compare_quantity(reference, predicted, unit, *, relative_tolerance=.01, phase_tolerance_deg=1.0):
    reference = reference if reference is not None and math.isfinite(reference) else None
    predicted = predicted if predicted is not None and math.isfinite(predicted) else None
    if reference is None or predicted is None:
        return {"status": "both_missing" if reference is predicted else "predicted_missing" if predicted is None else "reference_missing",
                "absolute_error": None, "relative_error": None}
    error = abs((predicted - reference + 180) % 360 - 180) if unit == "deg" else abs(predicted - reference)
    tolerance = phase_tolerance_deg if unit == "deg" else abs(reference) * relative_tolerance
    agrees = error <= tolerance and (unit == "deg" or reference * predicted >= 0)
    return {"status": "agree" if agrees else "disagree", "absolute_error": error,
            "relative_error": error / abs(reference) if reference and unit != "deg" else None}
