"""Versioned empirical pause-response models; not inferred material constitutive laws."""

import numpy as np
from scipy.optimize import least_squares

from mechscape.preprocess.joint_fitting import uncertainty
from mechscape.preprocess.recipes import PauseFitOptions, PauseQualityParameters


MODEL_LABELS = {"double_exponential": "Double exponential", "stretched_exponential": "Stretched exponential",
                "power_law": "Regularized power law"}


def fit_pause_model(t, y, model, options=None, accept_increase=True, quality=None, cancelled=lambda: False):
    """Return SI-valued metrics, fitted samples and characteristic-time markers."""
    if model not in MODEL_LABELS:
        raise ValueError(f"Unknown pause model: {model}")
    options = PauseFitOptions.model_validate(options or {})
    quality = PauseQualityParameters.model_validate(quality or {})
    t, y = np.asarray(t, dtype=float), np.asarray(y, dtype=float)
    if t.ndim != 1 or y.shape != t.shape or len(t) < 25:
        raise ValueError("Additional pause models require at least 25 paired samples")
    if not np.isfinite(t).all() or not np.isfinite(y).all() or np.any(np.diff(t) <= 0):
        raise ValueError("Pause fit requires finite samples and strictly increasing time")
    elapsed = t - t[0]
    duration = float(elapsed[-1])
    dt = float(np.median(np.diff(t)))
    low = options.tau_min_s or float(np.min(np.diff(t))) / 10
    high = options.tau_max_s or max(duration * 100, 1e-6)
    if model != "power_law" and low >= high:
        raise ValueError("Resolved minimum time constant must be less than maximum")
    center = float(np.mean(y))
    scale = max(float(np.ptp(y)), float(np.std(y)), 1e-15)
    x, target = elapsed / duration, (y - center) / scale
    amplitude_low = -np.inf if accept_increase else 0
    reference = options.power_time_reference_s or dt

    if model == "double_exponential":
        def design(p):
            return np.column_stack([np.ones(len(x)), np.exp(-x / np.exp(p[3])), np.exp(-x / np.exp(p[4]))])
        bounds = ([-np.inf, amplitude_low, amplitude_low, np.log(low / duration), np.log(low / duration)],
                  [np.inf, np.inf, np.inf, np.log(high / duration), np.log(high / duration)])
        nonlinear = [(.01, .1), (.03, .3), (.1, 1), (.3, 3), (.01, 1), (.1, 3)]
        starts = [[0, 0, 0, np.log(np.clip(a, low / duration, high / duration)),
                   np.log(np.clip(b, low / duration, high / duration))] for a, b in nonlinear]
        n_linear, shape_indices = 3, [3, 4]
        names = ["baseline", "amplitude_fast", "amplitude_slow", "tau_fast_s", "tau_slow_s"]
    elif model == "stretched_exponential":
        def design(p):
            return np.column_stack([np.ones(len(x)), np.exp(-(x / np.exp(p[2])) ** p[3])])
        bounds = ([-np.inf, amplitude_low, np.log(low / duration), options.beta_min],
                  [np.inf, np.inf, np.log(high / duration), options.beta_max])
        starts = [[0, 0, np.log(np.clip(tau, low / duration, high / duration)),
                   np.clip(beta, options.beta_min, options.beta_max)] for tau in [.05, .2, .8, 3] for beta in [.4, .8]]
        n_linear, shape_indices = 2, [2, 3]
        names = ["baseline", "amplitude", "time_constant_s", "beta"]
    else:
        def design(p):
            return np.column_stack([np.ones(len(x)), np.exp(-p[2] * np.log1p(elapsed / reference))])
        bounds = ([-np.inf, amplitude_low, options.alpha_min], [np.inf, np.inf, options.alpha_max])
        starts = [[0, 0, np.clip(alpha, options.alpha_min, options.alpha_max)] for alpha in [.15, .5, 1, 1.5]]
        n_linear, shape_indices = 2, [2]
        names = ["baseline", "amplitude", "alpha"]

    def prediction(p):
        return design(p) @ p[:n_linear]

    def residual(p):
        if cancelled():
            raise InterruptedError("Pause fitting cancelled")
        return prediction(p) - target

    fits = []
    for start in starts:
        if cancelled():
            raise InterruptedError("Pause fitting cancelled")
        linear = np.linalg.lstsq(design(start), target, rcond=None)[0]
        if not accept_increase:
            linear[1:] = np.maximum(linear[1:], 1e-8)
            linear[0] = float(np.mean(target - design(start)[:, 1:] @ linear[1:]))
        start[:n_linear] = linear
        fit = least_squares(residual, start, bounds=bounds, x_scale="jac", max_nfev=1500,
                            ftol=1e-10, xtol=1e-10, gtol=1e-10)
        if fit.success and np.isfinite(fit.fun).all():
            fits.append(fit)
    if not fits:
        raise ValueError(f"{MODEL_LABELS[model]} optimizer did not converge")
    fit = min(fits, key=lambda item: item.cost)
    p = fit.x.copy()
    stderr = uncertainty(fit.jac, residual(p))
    fitted = prediction(p) * scale + center
    rms = float(np.sqrt(np.mean((y - fitted) ** 2)))
    noise = max(rms, np.finfo(float).eps * max(float(np.max(np.abs(y))), 1e-30))
    snr = float(np.ptp(fitted) / noise)
    log_time_indices = {3, 4} if model == "double_exponential" else {2} if model == "stretched_exponential" else set()
    errors = {names[i]: None if stderr is None else float(stderr[i] if i in log_time_indices else stderr[i] / max(abs(p[i]), 1e-30))
              for i in shape_indices}
    warnings = []
    if any(errors[names[i]] is None or errors[names[i]] > quality.max_relative_tau_se for i in shape_indices):
        warnings.append("Pause model parameters are not locally identifiable")
    if any(fit.active_mask[i] != 0 or min(p[i] - bounds[0][i], bounds[1][i] - p[i]) < .01 * (bounds[1][i] - bounds[0][i]) for i in shape_indices):
        warnings.append("Pause model parameter is near an optimizer bound")
    if snr < quality.min_signal_snr:
        warnings.append("Pause response is small relative to fit residuals")

    values = {"baseline": float(p[0] * scale + center), "amplitude": float(p[1] * scale)}
    markers = []
    if model == "double_exponential":
        order = np.argsort(p[3:5])
        taus = np.exp(p[3:5][order]) * duration
        amplitudes = p[1:3][order] * scale
        values = {"baseline": values["baseline"], "amplitude_fast": float(amplitudes[0]), "amplitude_slow": float(amplitudes[1]),
                  "tau_fast_s": float(taus[0]), "tau_slow_s": float(taus[1])}
        errors = {f"tau_{name}_s": errors[names[3 + int(i)]] for name, i in zip(["fast", "slow"], order)}
        if taus[1] / taus[0] < 1.5:
            warnings.append("Double-exponential time constants are poorly separated")
        if amplitudes[0] * amplitudes[1] < 0:
            warnings.append("Double-exponential amplitudes have opposing signs")
        markers = [(f"{name.capitalize()} time constant", float(tau), values["baseline"] + float(np.sum(amplitudes * np.exp(-tau / taus))))
                   for name, tau in zip(["fast", "slow"], taus) if tau <= duration]
    elif model == "stretched_exponential":
        tau = float(np.exp(p[2]) * duration)
        values.update(time_constant_s=tau, beta=float(p[3]), time_constant_kind="stretched_characteristic_time")
        if tau <= duration:
            markers = [("Characteristic time", tau, values["baseline"] + values["amplitude"] / np.e)]
    else:
        values.update(alpha=float(p[2]), power_time_reference_s=reference)

    normalized_sse = float(np.dot(fit.fun, fit.fun))
    n, k = len(t), len(p) + 1  # Include fitted residual variance in the information criterion.
    aicc = n * np.log(max(normalized_sse / n, np.finfo(float).tiny)) + 2 * k + 2 * k * (k + 1) / (n - k - 1)
    total_variance = float(np.dot(y - np.mean(y), y - np.mean(y)))
    resolved_options = {"power_time_reference_s": reference, "alpha_min": options.alpha_min, "alpha_max": options.alpha_max} if model == "power_law" else {"tau_min_s": low, "tau_max_s": high}
    if model == "stretched_exponential":
        resolved_options.update(beta_min=options.beta_min, beta_max=options.beta_max)
    metrics = {**values, "fit_model": model, "fit_method": "pause_models_v1.3", "residual_rms": rms,
               "r_squared": 1 - rms ** 2 * n / total_variance if total_variance > 0 and np.ptp(y) > 0 else None,
               "aicc_normalized": float(aicc), "n_fit_samples": n, "fit_time_origin_s": float(t[0]),
               "recording_duration_s": duration, "signal_snr": snr, "fit_valid": not warnings,
               "fit_warnings": warnings, "relative_parameter_standard_errors": errors,
               "resolved_fit_options": resolved_options,
               "parameter_units": {name: "s" if name.endswith("_s") else "1" if name in {"alpha", "beta"} else "response" for name in values if name != "time_constant_kind"}}
    return metrics, fitted, [{"kind": "point", "label": label, "x": float(t[0]) + tau, "y": y_value,
                              "value": tau, "unit": "s"} for label, tau, y_value in markers]
