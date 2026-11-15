"""Pure image registration fitting, shared by previews and commits."""
import numpy as np

def fit_registration(body):
    method = str(body.get("method", "manual"))
    metrics: dict[str, float] = {}
    thin_plate_spline = None
    if method == "manual":
        affine = np.asarray(body.get("affine"), dtype=float)
        if affine.shape != (3, 3) or not np.isfinite(affine).all():
            raise ValueError("Manual registration requires a finite 3 x 3 affine matrix")
        if abs(float(np.linalg.det(affine[:2, :2]))) < 1e-12:
            raise ValueError("Manual affine is singular")
    else:
        source = np.asarray(body.get("source_points_px", []), dtype=float)
        target = np.asarray(body.get("target_points", []), dtype=float)
        if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 2:
            raise ValueError("Registration landmarks must be matching N x 2 arrays")
        if method == "affine":
            from mechscape.science.registration.landmark import fit_affine, landmark_residuals

            affine = fit_affine(source, target, model="affine")
            metrics.update(landmark_residuals(affine, source, target))
        elif method == "tps":
            from mechscape.science.registration.landmark import fit_tps

            smoothing = float(body.get("smoothing", 1.0))
            model = fit_tps(source, target, smoothing=smoothing)
            affine = np.asarray(model.affine_part)
            thin_plate_spline = {
                "type": "thin_plate_spline",
                "src": source.tolist(),
                "dst": target.tolist(),
                "smoothing": smoothing,
            }
        else:
            raise ValueError("Registration method must be manual, affine, or tps")
    determinant = float(np.linalg.det(np.asarray(affine)[:2, :2]))
    metrics.setdefault("jacobian_det_mean", determinant)
    metrics.setdefault("n_landmarks", float(len(body.get("source_points_px", []))))
    return np.asarray(affine), thin_plate_spline, metrics
