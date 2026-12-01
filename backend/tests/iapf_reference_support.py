"""Direct dependency reference, independent of the production IAPF implementation."""

import numpy as np
from specparam import SpectralModel


def reference_iapf(freqs, psd):
    selected = (freqs >= 3) & (freqs <= 30)
    f = freqs[selected]
    power = np.maximum(np.mean(psd, axis=0)[selected], 1e-20)
    model = SpectralModel(aperiodic_mode="fixed", periodic_mode="gaussian",
                          peak_width_limits=[1, 8], max_n_peaks=4, peak_threshold=1.5, verbose=False)
    model.fit(f, power)
    parameters = np.asarray(model.results.get_params("periodic", version="fit")).reshape(-1, 3)
    candidates = sorted((row for row in parameters if 7 <= row[0] <= 13),
                        key=lambda row: (-float(row[1]), float(row[0])))
    peak = float(candidates[0][0]) if candidates else None
    background = np.power(10., model.results.model.get_component("aperiodic", space="log"))
    alpha = (f >= 7) & (f <= 13)
    weights = np.maximum(power[alpha] - background[alpha], 0.)
    alpha_excess = float(weights.sum() / background[alpha].sum())
    log_excess = float(np.max(np.log10(power[alpha]) - np.log10(background[alpha])))
    cog = (float(np.average(f[alpha], weights=weights))
           if weights.sum() > 0 and alpha_excess >= .02 and log_excess >= .05 else None)
    r2, mae = float(model.get_metrics("gof", "rsquared")), float(model.get_metrics("error", "mae"))
    value = source = None
    if r2 >= .8 and mae <= .2:
        if candidates and candidates[0][1] >= .2:
            value, source = peak, "peak"
        elif cog is not None:
            value, source = cog, "cog"
    return {"value": value, "source": source, "peak_hz": peak,
            "cog_hz": cog, "model_r2": r2, "model_error": mae}
