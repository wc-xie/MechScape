"""Native 1.2 bounded, dimensionless fits; no vendor-algorithm equivalence claim."""

import numpy as np
from scipy.optimize import least_squares, minimize_scalar


def uncertainty(jacobian, residuals):
    """Local IID-residual standard errors, not biological confidence intervals."""
    _, singular, vectors = np.linalg.svd(jacobian, full_matrices=False)
    if len(singular) != jacobian.shape[1] or singular[-1] <= singular[0] * 1e-10:
        return None
    variance = np.dot(residuals, residuals) / max(1, len(residuals) - jacobian.shape[1])
    covariance = (vectors.T / singular ** 2) @ vectors * variance
    return np.sqrt(np.maximum(np.diag(covariance), 0))


def joint_elasticity(tip_position, force, coefficient, power, parameters, cancelled=lambda: False):
    if not np.isfinite(tip_position).all() or not np.isfinite(force).all():
        raise ValueError("Joint fit requires finite calibrated samples")
    span = float(np.ptp(tip_position))
    if span <= 0 or len(force) < parameters["min_contact_samples"] + 3:
        raise ValueError("Insufficient tip-position range or samples for joint fitting")
    origin = float(np.median(tip_position))
    x = (origin - tip_position) / span
    scale = max(float(np.ptp(force)), float(np.std(force)), 1e-15)
    y = force / scale
    modulus_scale = scale / (coefficient * span ** power)
    max_modulus = parameters["max_modulus_pa"] / modulus_scale
    bounds = ([0, float(x.min()), -np.inf], [max_modulus, float(x.max()), np.inf])

    def prediction(p):
        return p[2] + p[0] * np.maximum(x - p[1], 0) ** power

    def residual(p):
        if cancelled():
            raise InterruptedError("Joint fitting cancelled")
        return prediction(p) - y

    def jacobian(p):
        d = np.maximum(x - p[1], 0)
        contact = x > p[1]
        return np.column_stack([d ** power, -power * p[0] * np.where(contact, d ** (power - 1), 0), np.ones(len(x))])

    fits = []
    for quantile in [.2, .5, .8]:
        contact = float(np.quantile(x, quantile))
        design = np.column_stack([np.maximum(x - contact, 0) ** power, np.ones(len(x))])
        amplitude, baseline = np.linalg.lstsq(design, y, rcond=None)[0]
        fit = least_squares(residual, [np.clip(amplitude, max_modulus * 1e-12, max_modulus * .99), contact, baseline],
                            jac=jacobian, bounds=bounds, x_scale="jac", max_nfev=1000)
        if fit.success:
            fits.append(fit)
    if not fits:
        raise ValueError("Joint elasticity optimizer did not converge")
    fit = min(fits, key=lambda value: value.cost)
    amplitude, contact, baseline = fit.x
    n_contact = int(np.sum(x > contact))
    if n_contact < parameters["min_contact_samples"]:
        raise ValueError("Insufficient positive-indentation samples after joint fitting")
    errors = residual(fit.x)
    rms = float(np.sqrt(np.mean(errors ** 2)))
    stderr = uncertainty(fit.jac, errors)
    relative_se = float(stderr[0] / amplitude) if stderr is not None and amplitude > 0 else None
    snr = float(np.ptp(prediction(fit.x)) / max(rms, np.finfo(float).eps * max(np.max(np.abs(y)), 1)))
    warnings = []
    if fit.active_mask[0] == -1 or amplitude >= max_modulus * .99:
        warnings.append("Modulus is near an optimizer bound")
    if min(contact - x.min(), x.max() - contact) <= .01:
        warnings.append("Contact position is near the selected-range boundary")
    if relative_se is None or relative_se > parameters["max_relative_modulus_se"]:
        warnings.append("Modulus/contact/baseline are not locally identifiable")
    if snr < parameters["min_signal_snr"]:
        warnings.append("Elastic response is small relative to fit residuals")
    metrics = {"young_modulus": amplitude * modulus_scale, "residual_rms_n": rms * scale,
               "contact_tip_position_m": origin - contact * span, "force_baseline_n": baseline * scale,
               "n_contact_samples": n_contact, "n_fit_samples": len(x), "relative_modulus_standard_error": relative_se,
               "signal_snr": snr, "fit_valid": not warnings, "fit_warnings": warnings, "fit_method": "joint_hertz_v1.2"}
    return metrics, prediction(fit.x) * scale


def profiled_exponential(t, y, accept_increase, cancelled=lambda: False):
    duration = float(t[-1])
    if duration <= 0 or not np.isfinite(t).all() or np.any(np.diff(t) <= 0) or not np.isfinite(y).all():
        raise ValueError("Pause fit requires finite samples and strictly increasing time")
    scale = max(float(np.ptp(y)), float(np.std(y)), 1e-15)
    center = float(np.mean(y))
    x, target = t / duration, (y - center) / scale
    low, high = float((t[1] - t[0]) / duration / 10), max(100.0, 1e-6 / duration)

    def profile(log_tau):
        if cancelled():
            raise InterruptedError("Pause fitting cancelled")
        decay = np.exp(-x / np.exp(log_tau))
        amplitude, baseline = np.linalg.lstsq(np.column_stack([decay, np.ones(len(x))]), target, rcond=None)[0]
        if not accept_increase and amplitude < 0:
            amplitude, baseline = 0.0, float(np.mean(target))
        error = baseline + amplitude * decay - target
        return float(np.dot(error, error)), baseline, amplitude

    grid = np.linspace(np.log(low), np.log(high), 41)
    costs = [profile(value)[0] for value in grid]
    candidates = [(cost, value) for cost, value in zip(costs, grid)]
    for i in range(1, len(grid) - 1):
        if costs[i] < costs[i - 1] and costs[i] < costs[i + 1]:
            result = minimize_scalar(lambda value: profile(value)[0], bounds=(grid[i - 1], grid[i + 1]), method="bounded")
            if result.success:
                candidates.append((result.fun, result.x))
    _, log_tau = min(candidates)
    _, baseline, amplitude = profile(log_tau)

    def prediction(p):
        return p[0] + p[1] * np.exp(-x / p[2])

    def residual(p):
        if cancelled():
            raise InterruptedError("Pause fitting cancelled")
        return prediction(p) - target

    fit = least_squares(residual, [baseline, amplitude, np.clip(np.exp(log_tau), low, high)],
                        bounds=([-np.inf, -np.inf if accept_increase else 0, low], [np.inf, np.inf, high]),
                        x_scale="jac", max_nfev=1500)
    if not fit.success:
        raise ValueError(f"Pause fit failed: {fit.message}")
    parameters = np.array([fit.x[0] * scale + center, fit.x[1] * scale, fit.x[2] * duration])
    stderr = uncertainty(fit.jac, residual(fit.x))
    relative_se = float(stderr[2] / fit.x[2]) if stderr is not None else None
    return parameters, prediction(fit.x) * scale + center, relative_se


def pause_quality(t, y, fitted, parameters, relative_se, quality):
    tau, duration = float(parameters[2]), float(t[-1])
    low, high = float((t[1] - t[0]) / 10), max(duration * 100, 1e-6)
    noise = max(float(np.sqrt(np.mean((y - fitted) ** 2))), np.finfo(float).eps * max(float(np.max(np.abs(y))), 1e-30))
    snr = float(abs(parameters[1]) * -np.expm1(-duration / tau) / noise)
    warnings = []
    if tau <= low * 1.01 or tau >= high * .99:
        warnings.append("Time constant is near an optimizer bound")
    if relative_se is None or relative_se > quality["max_relative_tau_se"]:
        warnings.append("Time constant is not locally identifiable")
    if snr < quality["min_signal_snr"]:
        warnings.append("Pause response is small relative to fit residuals")
    return {"fit_valid": not warnings, "fit_warnings": warnings, "relative_tau_standard_error": relative_se,
            "signal_snr": snr, "recording_duration_s": duration, "tau_duration_ratio": tau / duration,
            "fit_method": "profiled_exponential_v1.2"}
