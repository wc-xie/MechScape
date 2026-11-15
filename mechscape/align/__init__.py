"""Stage 3 coordinate registration with lazily-loaded scientific operations."""

__all__ = [
    "register",
    "fit_affine",
    "fit_tps",
    "landmark_residuals",
    "manual_correction",
    "icp",
    "image_contour",
    "points_hull",
    "ThinPlateSpline",
]


def register(*args, **kwargs):
    from mechscape.align.register import register as operation

    return operation(*args, **kwargs)


def __getattr__(name: str):
    modules = {
        "fit_affine": ("mechscape.align.landmark", "fit_affine"),
        "fit_tps": ("mechscape.align.landmark", "fit_tps"),
        "landmark_residuals": ("mechscape.align.landmark", "landmark_residuals"),
        "manual_correction": ("mechscape.align.manual", "manual_correction"),
        "icp": ("mechscape.align.contour", "icp"),
        "image_contour": ("mechscape.align.contour", "image_contour"),
        "points_hull": ("mechscape.align.contour", "points_hull"),
        "ThinPlateSpline": ("mechscape.align.tps", "ThinPlateSpline"),
    }
    if name not in modules:
        raise AttributeError(name)
    module_name, attribute = modules[name]
    from importlib import import_module

    return getattr(import_module(module_name), attribute)
