"""Legacy OmicsLayer YAML -> SpatialData store."""

import json

from spatialdata.transformations import get_transformation

from mechscape import COORD_REGISTERED, COORD_STAGE_UM
from mechscape.io.legacy_yaml import read_legacy_layer
from mechscape.io.store import IMAGE_KEY, TABLE_KEY, MechStore
from mechscape.migrate import migrate_layer

from .conftest import requires_sample


@requires_sample
def test_migrate_real_sample(sample_yaml, tmp_path):
    layer = read_legacy_layer(sample_yaml)
    out = tmp_path / "s.mscape.zarr"
    migrate_layer(sample_yaml, out, overwrite=True)

    store = MechStore.open(out)
    ad = store.sdata.tables[TABLE_KEY]

    # site count matches the legacy niche list (with positions)
    placed = [n for n in layer.niches if n.x_um is not None]
    assert ad.n_obs == len(placed)
    assert list(ad.obs["niche_id"]) == [n.id for n in placed]

    # obsm['spatial'] matches the legacy positions
    import numpy as np

    assert np.allclose(ad.obsm["spatial"], layer.positions_um())

    # channels are real vocabulary names with real units, never "unknown"
    for name in ad.var_names:
        assert ad.var.loc[name, "unit"] != "unknown"

    # image sits in stage_um; registration (if any) becomes the `registered` system
    img_cs = get_transformation(store.sdata.images[IMAGE_KEY], get_all=True)
    assert COORD_STAGE_UM in img_cs
    assert (COORD_REGISTERED in img_cs) == layer.was_registered

    # legacy blob preserved
    legacy = json.loads(ad.uns["legacy"])
    assert legacy["n_niches_total"] == len(layer.niches)


@requires_sample
def test_migrate_stage_um_matches_merge_json(sample_yaml, tmp_path):
    """Stage-1 parity: image pixel->stage_um mapping matches the legacy calibration."""
    import numpy as np

    layer = read_legacy_layer(sample_yaml)
    out = tmp_path / "s.mscape.zarr"
    migrate_layer(sample_yaml, out, overwrite=True)
    store = MechStore.open(out)

    seq = get_transformation(store.sdata.images[IMAGE_KEY], to_coordinate_system=COORD_STAGE_UM)
    # map image pixels (x, y) -> stage micrometres via the transform's own affine
    affine = seq.to_affine_matrix(input_axes=("x", "y"), output_axes=("x", "y"))
    px = np.array([[0, 0, 1], [1000, 0, 1], [0, 1000, 1]]).T
    xy_um = (affine @ px)[:2].T

    mx, my = layer.merge_origin_um
    assert np.allclose(xy_um[0], [mx, my], atol=1e-2)          # pixel (0,0) -> merge origin
    step = layer.pixel_to_um * 1000
    assert abs(xy_um[1][0] - (mx + step)) < 1e-1               # 1000 px in x
    assert abs(xy_um[2][1] - (my + step)) < 1e-1               # 1000 px in y
