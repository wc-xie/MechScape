import csv
from zipfile import ZipFile

import pytest

from mechscape.io.processed_tsv import read_processed_tsv
from mechscape.science.curves.jpk_parity import compare_jpk_tables, compare_quantity, read_jpk_reference
from mechscape.models.recipes import import_jpk_recipe, recipe_issues


def reference_table(tmp_path, mutate=lambda headers, row: None):
    scalar = [
        "Filename", "Position Index", "X Position", "Y Position",
        "Baseline Offset [N]", "Baseline Slope [N/m]", "Contact Point Offset [m]",
        "Young's Modulus [Pa]", "Contact Point [m]", "Baseline [N]", "ResidualRMS [N]",
        "Baseline Value [m]", "Decay Time [s]", "Amplitude [m]", "Start Time [s]", "Residual RMS [m]",
        "Baseline Value [N]", "Decay Time [s]", "Amplitude [N]", "Start Time [s]", "Residual RMS [N]",
    ]
    frequency = [
        "Oscillation Frequency [Hz]", "Force Amplitude [N]", "Force Phase [deg]",
        "Indentation Amplitude [m]", "Indentation Phase [deg]", "Indentation Mean [m]",
        "Phase Offset [deg]", "Phase Delta [deg]", "Youngs Modulus [Pa]",
        "Storage Modulus E' [Pa]", "Loss Modulus E'' [Pa]", "Shear Storage G' [Pa]",
        "Shear Loss G'' [Pa]", "Loss Tan", "Drag Correction [Pa]",
    ]
    headers = scalar + frequency * 2 + ["Adhesion [N]", "Minimum Value [N]", "Minimum Position [s]"]
    row = ["1"] * len(headers)
    row[:4] = [r"C:\raw\map-test_24.jpk-force", "99", "1e-6", "2e-6"]
    row[7], row[10], row[12], row[17] = "2700", "2e-11", ".3", ".8"
    row[21], row[29], row[36], row[44] = "10", "2000", "1", "1000"
    mutate(headers, row)
    path = tmp_path / "reference.tsv"
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerows([headers, row])
    return path


def test_reference_matches_raw_identity_and_duplicate_metrics_by_units_and_frequency(tmp_path):
    result, = read_jpk_reference(reference_table(tmp_path))
    assert (result.acquisition, result.curve_index, result.position_index) == ("map-test.jpk-force-map", 24, 99)
    assert (result.x_m, result.y_m) == (1e-6, 2e-6)
    assert result.metrics["elasticity/young_modulus"] == ("Pa", 2700)
    assert result.metrics["creep/time_constant"] == ("s", .3)
    assert result.metrics["relaxation/time_constant"] == ("s", .8)
    assert result.metrics["modulation/1Hz/young_modulus"] == ("Pa", 1000)
    assert result.metrics["modulation/10Hz/young_modulus"] == ("Pa", 2000)


@pytest.mark.parametrize("missing", ["", "NaN", "Infinity"])
def test_reference_retains_unitless_empty_operations_without_imputing_values(tmp_path, missing):
    def mutate(headers, row):
        for index in [7, 12, 13, 17, 18, 29, 51, 52, 53]:
            headers[index] = headers[index].split(" [")[0]
            row[index] = missing
    result, = read_jpk_reference(reference_table(tmp_path, mutate))
    assert result.metrics["creep/time_constant"] == ("s", None)
    assert result.metrics["relaxation/time_constant"] == ("s", None)
    assert result.metrics["modulation/10Hz/young_modulus"] == ("Pa", None)
    assert result.metrics["adhesion/adhesion"] == ("N", None)
    assert len(result.unitless_missing_columns) == 9


@pytest.mark.parametrize("index", [7, 13, 18, 29, 51])
def test_reference_rejects_populated_results_without_units(tmp_path, index):
    def mutate(headers, row):
        headers[index] = headers[index].split(" [")[0]
    with pytest.raises(ValueError, match="Cannot infer units"):
        read_jpk_reference(reference_table(tmp_path, mutate))


def test_reference_rejects_wrong_pause_units(tmp_path):
    def mutate(headers, row):
        headers[13] = "Amplitude [N]"
    with pytest.raises(ValueError, match="Unexpected JPK result column or units"):
        read_jpk_reference(reference_table(tmp_path, mutate))


def test_reference_rejects_duplicate_frequencies(tmp_path):
    def mutate(headers, row):
        row[36] = row[21]
    with pytest.raises(ValueError, match="Repeated JPK frequency"):
        read_jpk_reference(reference_table(tmp_path, mutate))


def test_processed_tsv_prefers_unit_labelled_static_modulus_over_dynamic_fallback(tmp_path):
    result = read_processed_tsv(reference_table(tmp_path))
    assert result.scalars["young_modulus"] == 2700
    assert result.scalars["fit_residual_rms"] == 2e-11
    assert result.sweep["young_modulus"].tolist() == [1000, 2000]
    def mutate(headers, row):
        row[7] = ""
    assert read_processed_tsv(reference_table(tmp_path, mutate)).scalars["young_modulus"] == 1000


def test_quantity_comparison_wraps_phase_and_distinguishes_missingness():
    assert compare_quantity(179.8, -179.8, "deg")["absolute_error"] == pytest.approx(.4)
    assert compare_quantity(179.8, -179.8, "deg")["status"] == "agree"
    assert compare_quantity(1, -1, "N")["status"] == "disagree"
    assert compare_quantity(0, 1e-20, "N")["status"] == "disagree"
    assert compare_quantity(1, float("nan"), "Pa")["status"] == "predicted_missing"
    assert compare_quantity(None, 1, "Pa")["status"] == "reference_missing"
    assert compare_quantity(None, None, "Pa")["status"] == "both_missing"


def test_full_table_phase_wrap_does_not_require_matching_signs(tmp_path):
    reference, predicted = tmp_path / "ref.tsv", tmp_path / "actual.tsv"
    reference.write_text("file\tindex\tPhase [deg]\na\t3\t179.8\n")
    predicted.write_text("file\tindex\tPhase [deg]\na\t3\t-179.8\n")
    assert compare_jpk_tables(reference, predicted)["status"] == "equivalent"


def test_jpk_sphere_radius_is_not_replaced_by_the_native_default(tmp_path):
    package = tmp_path / "sphere.jpk-proc-force"
    with ZipFile(package, "w") as archive:
        archive.writestr("header.properties", "\n".join([
            "jpk-data-file=process-force-scan", "operations.count=4",
            "operation.0.type=operation-recalibrate",
            "operation.1.type=operation-contact-point",
            "operation.2.type=operation-elasticity-fit",
            "operation.2.contact-model.type=sphere", "operation.2.radius=5e-6",
            "operation.3.type=operation-microrheology",
            "operation.3.tip-shape=sphere", "operation.3.tip-shape-parameter=3e-8",
        ]))
    recipe = import_jpk_recipe(package)
    assert recipe.nodes[3].parameters["tip_parameter"] == 5e-6
    assert recipe.nodes[4].parameters["tip_parameter"] == 3e-8
    assert any("equivalence" in issue for issue in recipe_issues(recipe))
