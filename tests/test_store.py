"""MechStore round-trips."""

import numpy as np
import pytest
from anndata import AnnData

from mechscape import COORD_REGISTERED, COORD_STAGE_UM
from mechscape.models.provenance import OpRecord
from mechscape.io.store import (
    IMAGE_KEY,
    SHAPES_KEY,
    TABLE_KEY,
    MechStore,
    remove_appledouble_files,
)


@pytest.fixture
def tiny_adata() -> AnnData:
    n = 6
    ad = AnnData(X=np.random.rand(n, 3).astype("float32"))
    ad.var_names = ["young_modulus", "storage_modulus", "loss_tangent"]
    ad.obs["niche_id"] = [f"{i + 1:03d}" for i in range(n)]
    ad.obsm["spatial"] = np.random.rand(n, 2) * 1000 - 500
    ad.uns["nested"] = {"a": [1, 2, {"b": 3}]}  # must survive via json-stringify
    return ad


def _shapes(ad):
    import geopandas as gpd
    from shapely.geometry import box

    return gpd.GeoDataFrame(
        {"geometry": [box(x - 5, y - 5, x + 5, y + 5) for x, y in ad.obsm["spatial"]],
         "niche_id": ad.obs["niche_id"].values}
    )


def test_create_put_reopen(tmp_path, tiny_adata):
    p = tmp_path / "s.mscape.zarr"
    st = MechStore.create(p, "smpl", overwrite=True)
    st.put_image(np.zeros((32, 24, 3), "uint8"), um_per_pixel=3.4,
                 origin_x_um=-100.0, origin_y_um=-50.0, scale_factors=[2])
    st.put_table(tiny_adata)
    st.put_site_shapes(_shapes(tiny_adata))
    st.add_provenance(OpRecord(op="migrate", op_version="0.1.0", metrics={"n": 6}))

    re = MechStore.open(p)
    assert re.sample_id == "smpl"
    assert set(re.sdata.images) == {IMAGE_KEY}
    assert re.sdata.tables[TABLE_KEY].n_obs == 6
    assert SHAPES_KEY in re.sdata.shapes
    assert re.provenance()["migrate"][0]["metrics"]["n"] == 6

    from spatialdata.transformations import get_transformation

    assert COORD_STAGE_UM in get_transformation(re.sdata.images[IMAGE_KEY], get_all=True)


def test_create_uses_unconsolidated_metadata(tmp_path):
    path = tmp_path / "unconsolidated.mscape.zarr"

    store = MechStore.create(path, "unconsolidated")

    assert store.sample_id == "unconsolidated"
    assert not (path / ".zmetadata").exists()
    assert not (path / "zmetadata").exists()
    assert MechStore.open(path).sample_id == "unconsolidated"


def test_remove_appledouble_files_only_removes_companions(tmp_path):
    store = tmp_path / "store.zarr"
    nested = store / "images" / "tissue"
    nested.mkdir(parents=True)
    (store / ".zattrs").write_text("{}", encoding="utf-8")
    (store / "._.zattrs").write_bytes(b"apple-double")
    (nested / ".zarray").write_text("{}", encoding="utf-8")
    (nested / "._.zarray").write_bytes(b"apple-double")

    removed = remove_appledouble_files(store)

    assert removed == 2
    assert (store / ".zattrs").exists()
    assert (nested / ".zarray").exists()
    assert not list(store.rglob("._*"))


def test_table_write_avoids_spatialdata_precreated_group(tmp_path, tiny_adata, monkeypatch):
    path = tmp_path / "table.mscape.zarr"
    store = MechStore.create(path, "table")

    def unexpected_write_element(*_args, **_kwargs):
        raise AssertionError("table persistence must bypass SpatialData.write_element")

    monkeypatch.setattr(store.sdata, "write_element", unexpected_write_element)
    store.put_table(tiny_adata)

    assert MechStore.open(path).sdata.tables[TABLE_KEY].n_obs == tiny_adata.n_obs


def test_put_image_replaces_existing_disk_element(tmp_path, tiny_adata):
    """A resumed import can replace an image loaded from an existing store."""
    p = tmp_path / "Lung.mscape.zarr"
    st = MechStore.create(p, "Lung", overwrite=True)
    st.put_image(
        np.zeros((32, 24, 3), "uint8"),
        um_per_pixel=1.0,
        origin_x_um=0.0,
        origin_y_um=0.0,
        scale_factors=[2],
    )
    st.put_table(tiny_adata)

    resumed = MechStore.open(p)
    resumed.put_image(
        np.full((32, 24, 3), 17, "uint8"),
        um_per_pixel=2.0,
        origin_x_um=10.0,
        origin_y_um=20.0,
        scale_factors=[2],
    )

    reopened = MechStore.open(p)
    image = reopened.sdata.images[IMAGE_KEY]["scale0"]["image"]
    assert np.asarray(image).mean() == 17
    assert reopened.sdata.tables[TABLE_KEY].n_obs == tiny_adata.n_obs


def test_registered_transform(tmp_path, tiny_adata):
    from spatialdata.transformations import Translation, get_transformation

    p = tmp_path / "s.mscape.zarr"
    st = MechStore.create(p, "smpl", overwrite=True)
    st.put_image(np.zeros((16, 16, 3), "uint8"), um_per_pixel=1.0, origin_x_um=0.0, origin_y_um=0.0)
    st.put_table(tiny_adata)
    st.put_site_shapes(_shapes(tiny_adata))
    st.set_registered_transform(Translation([10.0, -3.0], axes=("x", "y")))

    re = MechStore.open(p)
    cs = get_transformation(re.sdata.images[IMAGE_KEY], get_all=True)
    assert COORD_REGISTERED in cs


def test_registered_transform_can_be_replaced_and_reopened(tmp_path, tiny_adata):
    """Manual fine registration must replace an existing saved transform."""
    from spatialdata.transformations import Translation, get_transformation

    path = tmp_path / "reregister.mscape.zarr"
    store = MechStore.create(path, "reregister", overwrite=True)
    store.put_image(
        np.zeros((16, 16, 3), "uint8"),
        um_per_pixel=1.0,
        origin_x_um=0.0,
        origin_y_um=0.0,
    )
    store.put_table(tiny_adata)
    store.put_site_shapes(_shapes(tiny_adata))
    store.set_registered_transform(Translation([10.0, -3.0], axes=("x", "y")))
    store.set_registered_transform(Translation([24.0, 8.0], axes=("x", "y")))

    reopened = MechStore.open(path)
    transform = get_transformation(
        reopened.sdata.images[IMAGE_KEY], to_coordinate_system=COORD_REGISTERED
    )
    affine = transform.to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
    assert np.allclose(affine[:2, 2], [24.0, 8.0])
