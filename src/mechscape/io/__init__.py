"""Readers, writers, and the lazily-loaded SpatialData store."""

TABLE_KEY = "mech"
IMAGE_KEY = "tissue"
SHAPES_KEY = "mech_sites"

__all__ = ["MechStore", "TABLE_KEY", "IMAGE_KEY", "SHAPES_KEY"]


def __getattr__(name: str):
    if name == "MechStore":
        from mechscape.io.store import MechStore

        return MechStore
    raise AttributeError(name)
