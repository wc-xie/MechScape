"""Golden-style checks for deterministic guided analysis operations."""

from __future__ import annotations

import numpy as np
from anndata import AnnData

from mechscape.science.analysis.guided import run_guided_analysis
from mechscape.models.project import AnalysisRequest, SelectionGroup


def _fixture() -> AnnData:
    values = np.array(
        [
            [1.0, 8.0],
            [2.0, 7.0],
            [3.0, 6.0],
            [8.0, 3.0],
            [9.0, 2.0],
            [10.0, 1.0],
        ]
    )
    adata = AnnData(values)
    adata.var_names = ["elasticity", "viscosity"]
    adata.obs["niche_id"] = [f"niche-{index}" for index in range(len(values))]
    adata.obsm["spatial"] = np.array(
        [[0, 0], [1, 0], [2, 0], [8, 0], [9, 0], [10, 0]], dtype=float
    )
    return adata


def test_group_compare_reports_effect_and_fdr() -> None:
    groups = [
        SelectionGroup(id="soft", name="Soft", niche_ids=["niche-0", "niche-1", "niche-2"]),
        SelectionGroup(id="stiff", name="Stiff", niche_ids=["niche-3", "niche-4", "niche-5"]),
    ]
    request = AnalysisRequest(kind="group_compare", group_ids=["soft", "stiff"])

    result = run_guided_analysis(_fixture(), request, groups)

    assert [row["channel"] for row in result["rows"]] == ["elasticity", "viscosity"]
    assert result["rows"][0]["median_a"] == 2.0
    assert result["rows"][0]["median_b"] == 9.0
    assert result["rows"][0]["rank_biserial"] == -1.0
    assert all(0 <= row["q_value"] <= 1 for row in result["rows"])


def test_projection_and_clustering_are_deterministic() -> None:
    adata = _fixture()
    pca = run_guided_analysis(
        adata, AnalysisRequest(kind="pca", params={"components": 2}), []
    )
    first = run_guided_analysis(
        adata, AnalysisRequest(kind="cluster", params={"clusters": 2}, seed=17), []
    )
    second = run_guided_analysis(
        adata, AnalysisRequest(kind="cluster", params={"clusters": 2}, seed=17), []
    )

    assert pca["n_components"] == 2
    assert len(pca["scores"]) == adata.n_obs
    assert first == second
    assert len({row["cluster"] for row in first["assignments"]}) == 2


def test_spatial_statistics_return_niche_linked_results() -> None:
    adata = _fixture()
    moran = run_guided_analysis(
        adata, AnalysisRequest(kind="moran", channels=["elasticity"], params={"neighbors": 2}), []
    )
    variogram = run_guided_analysis(
        adata, AnalysisRequest(kind="variogram", channels=["elasticity"], params={"bins": 4}), []
    )

    assert moran["rows"][0]["moran_i"] is not None
    assert {row["niche_id"] for row in moran["local"]} == set(adata.obs["niche_id"])
    assert variogram["rows"][0]["lags"]
    assert variogram["max_distance_um"] == 10.0
