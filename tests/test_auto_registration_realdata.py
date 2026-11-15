"""Read-only validation against the mounted Breast BF–Masson project."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from mechscape.science.registration.auto_registration import get_provider
from mechscape.science.registration.tps import ThinPlateSpline
from mechscape.io.store import MechStore


PROJECT = Path(
    "/Volumes/OmicsDisk/MechScape/omics_data/mechanomics/By-Tissue/"
    "Breast_cancer/Breast_cancer.mscape.zarr"
)
LANDMARKS = Path(__file__).parent / "data" / "breast_bf_masson_landmarks.json"
COARSE_AFFINE = [
    [0.2473303501026317, 0.0, -5747.017392541773],
    [0.0, -0.2473303501026317, 10173.760791605384],
    [0.0, 0.0, 1.0],
]


def _map(points: np.ndarray, variant: dict) -> np.ndarray:
    tps = variant.get("thin_plate_spline")
    if tps:
        return ThinPlateSpline.from_dict(tps)(points)
    affine = np.asarray(variant["affine"], dtype=float)
    return (affine @ np.c_[points, np.ones(len(points))].T).T[:, :2]


def _write_landmark_report(
    path: Path,
    target: np.ndarray,
    coarse: np.ndarray,
    refined: np.ndarray,
) -> None:
    all_points = np.vstack([target, coarse, refined])
    low, high = all_points.min(axis=0), all_points.max(axis=0)
    scale = np.array([920, 620]) / np.maximum(high - low, 1)

    def screen(points: np.ndarray) -> np.ndarray:
        result = (points - low) * scale + np.array([30, 30])
        result[:, 1] = 680 - result[:, 1]
        return result

    image = Image.new("RGB", (980, 720), "white")
    draw = ImageDraw.Draw(image)
    target_px, coarse_px, refined_px = screen(target), screen(coarse), screen(refined)
    for expected, before, after in zip(target_px, coarse_px, refined_px):
        draw.line((*expected, *before), fill=(210, 75, 60), width=2)
        draw.line((*expected, *after), fill=(35, 145, 125), width=2)
        draw.ellipse(
            (expected[0] - 3, expected[1] - 3, expected[0] + 3, expected[1] + 3),
            fill=(30, 35, 38),
        )
    draw.text((25, 10), "Red: coarse error   Green: automatic-registration error", fill=(30, 35, 38))
    image.save(path)


@pytest.mark.realdata
@pytest.mark.skipif(not PROJECT.is_dir(), reason="mounted Breast project is unavailable")
def test_breast_bf_masson_registration(tmp_path: Path) -> None:
    pytest.importorskip("SimpleITK")
    store = MechStore.open(PROJECT)
    layers = store.manifest.get("microscopy_catalog", {}).get("layers", [])
    stored_layer = next(item for item in layers if item.get("name") == "Masson_Breast Cancer")
    assert stored_layer["registered"] is True
    assert store.sdata.tables["mech"].n_obs == 456
    assert len(store.manifest.get("qi_catalog", {}).get("rois", [])) == 22

    # The mounted project is interactive and may already contain a result from
    # an earlier validation run.  Always start this read-only benchmark from a
    # fixed coarse transform so its accuracy does not depend on user state.
    layer = copy.deepcopy(stored_layer)
    layer["registration"] = {
        "affine": COARSE_AFFINE,
        "method": "manual",
        "stale": False,
    }
    layer["registration_revision"] = 0

    candidate = get_provider("transmodality_mi_v1").run(
        store,
        layer,
        progress=lambda *_: None,
        cancelled=lambda: False,
    )
    assert candidate["recommended_variant"] == "deformable"
    selected = candidate["variants"][candidate["recommended_variant"]]
    payload = json.loads(LANDMARKS.read_text(encoding="utf-8"))
    source = np.asarray([item["source_px"] for item in payload["landmarks"]], dtype=float)
    target = np.asarray([item["target_um"] for item in payload["landmarks"]], dtype=float)
    coarse = _map(source, {"affine": COARSE_AFFINE})
    refined = _map(source, selected)
    coarse_error = np.linalg.norm(coarse - target, axis=1)
    refined_error = np.linalg.norm(refined - target, axis=1)
    improvement = 1.0 - float(np.median(refined_error) / np.median(coarse_error))

    assert improvement >= 0.30
    assert float(np.median(refined_error)) <= 150.0
    assert float(np.percentile(refined_error, 90)) <= 400.0
    metrics = selected["metrics"]
    assert metrics["jacobian_ratio_min"] >= 0.25
    assert metrics["jacobian_ratio_max"] <= 4.0
    assert metrics["normalized_mutual_information"] > candidate["baseline_metrics"][
        "normalized_mutual_information"
    ]

    report = {
        "candidate_id": candidate["candidate_id"],
        "variant": candidate["recommended_variant"],
        "n_landmarks": len(source),
        "coarse_median_tre_um": float(np.median(coarse_error)),
        "refined_median_tre_um": float(np.median(refined_error)),
        "refined_p90_tre_um": float(np.percentile(refined_error, 90)),
        "median_improvement_fraction": improvement,
        "metrics": metrics,
        "warnings": candidate["warnings"],
    }
    (tmp_path / "breast-auto-registration.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    _write_landmark_report(
        tmp_path / "breast-auto-registration-landmarks.png", target, coarse, refined
    )
