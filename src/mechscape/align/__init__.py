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
    from mechscape.application.registration import register as operation

    return operation(*args, **kwargs)


def __getattr__(name: str):
    modules = {
        "fit_affine": ("mechscape.science.registration.landmark", "fit_affine"),
        "fit_tps": ("mechscape.science.registration.landmark", "fit_tps"),
        "landmark_residuals": ("mechscape.science.registration.landmark", "landmark_residuals"),
        "manual_correction": ("mechscape.science.registration.manual", "manual_correction"),
        "icp": ("mechscape.science.registration.contour", "icp"),
        "image_contour": ("mechscape.science.registration.contour", "image_contour"),
        "points_hull": ("mechscape.science.registration.contour", "points_hull"),
        "ThinPlateSpline": ("mechscape.science.registration.tps", "ThinPlateSpline"),
    }
    if name not in modules:
        raise AttributeError(name)
    module_name, attribute = modules[name]
    from importlib import import_module

    return getattr(import_module(module_name), attribute)
