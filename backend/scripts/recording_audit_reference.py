"""Independent audit math; no production spectral or metric implementations."""

import numpy as np
from scipy import signal
import json
import struct


def read_source(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    channels = manifest["Channels"]
    selected = [c["StreamIndex"] for c in channels if str(c["Kind"]).lower() in
                {"1", "2", "reference", "bipolar"} and c["Unit"] == "V"]
    names = [c["Label"] or "" for c in channels if c["StreamIndex"] in selected]
    header = struct.Struct("<qiiq")
    blocks, previous_end, gaps = [], None, 0
    for path in sorted(directory.glob("samples-*.bin")):
        with path.open("rb") as stream:
            while packet := stream.read(header.size):
                if len(packet) != header.size:
                    raise ValueError("truncated batch header")
                counter, count, columns, ticks = header.unpack(packet)
                if count <= 0 or columns != len(channels):
                    raise ValueError("invalid batch dimensions")
                if previous_end is not None:
                    if counter < previous_end:
                        raise ValueError("overlapping or unordered sample batches")
                    gaps += counter - previous_end
                    if counter > previous_end:
                        blocks.append(np.full((counter - previous_end, len(names)), np.nan))
                payload = stream.read(count * columns * 8)
                if len(payload) != count * columns * 8:
                    raise ValueError("truncated sample payload")
                blocks.append(np.frombuffer(payload, dtype="<f8").reshape(count, columns)[:, selected])
                previous_end = counter + count
    return np.vstack(blocks), names, float(manifest["SamplingRateHz"]), gaps


def filtered(raw, fs, low, high, notch):
    values = np.asarray(raw, dtype=float)
    if notch is not None:
        b, a = signal.iirnotch(notch, 30, fs=fs)
        values = signal.filtfilt(b, a, values, axis=0)
    sos = signal.butter(4, [low, high], fs=fs, btype="bandpass", output="sos")
    return signal.sosfiltfilt(sos, values, axis=0)


def clean(epoch):
    if not np.isfinite(epoch).all() or np.max(np.abs(epoch)) > 150e-6:
        return False
    if np.any(np.ptp(epoch, axis=0) < 0.5e-6):
        return False
    required = max(3, int(np.ceil(len(epoch) * .01)))
    return all(max(np.sum(col == col.min()), np.sum(col == col.max())) < required
               for col in epoch.T)


def periodogram(epoch, fs):
    window = signal.windows.hann(len(epoch), sym=False)
    centered = epoch - epoch.mean(axis=0)
    transformed = np.fft.rfft(centered * window[:, None], axis=0)
    density = np.abs(transformed) ** 2 / (fs * np.dot(window, window))
    density[1:-1] *= 2
    return density.T


def welch(values, fs, low, high, *, annotate_artifacts=False):
    size, step = round(4 * fs), round(2 * fs)
    epochs = [values[s:s + size] for s in range(0, len(values) - size + 1, step)]
    valid = [epoch for epoch in epochs if clean(epoch)]
    accepted = [epoch for epoch in epochs if np.isfinite(epoch).all()] if annotate_artifacts else valid
    if not accepted or (not annotate_artifacts and len(valid) / len(epochs) < .75):
        return None, None, len(valid), len(epochs)
    freq = np.fft.rfftfreq(size, 1 / fs)
    mask = (freq >= low) & (freq <= high)
    density = np.maximum(np.mean([periodogram(e, fs) for e in accepted], axis=0), 1e-20)
    return freq[mask], density[:, mask], len(valid), len(epochs)


def integrate(freq, density, low, high, interpolate=True):
    if low >= high or low < freq[0] or high > freq[-1]:
        raise ValueError("band outside reference grid")
    if interpolate:
        axis = np.r_[low, freq[(freq > low) & (freq < high)], high]
        values = np.interp(axis, freq, density)
    else:
        mask = (freq >= low) & (freq <= high)
        axis, values = freq[mask], density[mask]
    return float(np.trapezoid(values, axis))


def iapf_details(freq, density):
    from scipy.signal import find_peaks

    power = density.mean(axis=0)
    fit = (freq >= 3) & (freq <= 30) & ~((freq >= 7) & (freq <= 13))
    x, y = np.log10(freq[fit]), np.log10(power[fit])
    # Closed-form OLS, deliberately not production np.polyfit.
    slope = np.dot(x - x.mean(), y - y.mean()) / np.dot(x - x.mean(), x - x.mean())
    intercept = y.mean() - slope * x.mean()
    mask = (freq >= 7) & (freq <= 13)
    alpha = freq[mask]
    baseline = 10 ** (intercept + slope * np.log10(alpha))
    residual = np.maximum(power[mask] - baseline, 0)
    mass = float(residual.sum())
    cog = float(np.dot(alpha, residual) / mass) if mass > 0 else None
    excess = mass / max(float(baseline.sum()), 1e-20)
    effective = mass ** 2 / float(np.dot(residual, residual)) if mass > 0 else 0.0
    peaks, properties = find_peaks(residual, prominence=0, width=1.2)
    accepted = [(int(p), float(prom / max(baseline[p], 1e-20)), float(width))
                for p, prom, width in zip(peaks, properties['prominences'], properties['widths'])
                if prom / max(baseline[p], 1e-20) >= .2]
    best = max(accepted, key=lambda item: residual[item[0]]) if accepted else None
    fitted = intercept + slope * x
    source = 'peak' if best else 'cog' if cog is not None and excess >= .2 and effective >= 3 else None
    return dict(peak_hz=float(alpha[best[0]]) if best else None, cog_hz=cog, source=source,
                model_error=float(np.mean(np.abs(y - fitted))),
                model_r2=float(1 - np.sum((y - fitted) ** 2) / np.sum((y - y.mean()) ** 2)),
                peak_prominence_ratio=best[1] if best else None, peak_width_bins=best[2] if best else None,
                cog_excess_ratio=excess, cog_effective_bins=effective)


def iapf(freq, density):
    detail = iapf_details(freq, density)
    return detail['peak_hz'] if detail['source'] == 'peak' else detail['cog_hz'] if detail['source'] == 'cog' else None


def iapf_specparam_details(freq, density):
    if freq is None or density is None:
        return None
    from specparam import SpectralModel

    power = np.maximum(np.asarray(density, dtype=np.float64).mean(axis=0), 1e-20)
    fit_mask = (freq >= 3.0) & (freq <= 30.0)
    fit_freqs, fit_psd = freq[fit_mask], power[fit_mask]
    model = SpectralModel(aperiodic_mode="fixed", periodic_mode="gaussian",
                          peak_width_limits=[1.0, 8.0], max_n_peaks=4, peak_threshold=1.5, verbose=False)
    model.fit(fit_freqs, fit_psd)
    r2 = float(model.get_metrics("gof", "rsquared"))
    mae = float(model.get_metrics("error", "mae"))
    peaks = np.asarray(model.results.get_params("periodic", version="fit"), dtype=np.float64)
    peaks = peaks.reshape((-1, 3)) if peaks.size else np.empty((0, 3), dtype=np.float64)
    alpha_peaks = [row for row in peaks if 7.0 <= row[0] <= 13.0]
    alpha_peaks.sort(key=lambda row: (-float(row[1]), float(row[0])))
    ap_log = np.asarray(model.results.model.get_component("aperiodic", space="log"), dtype=np.float64)
    alpha_mask = (fit_freqs >= 7.0) & (fit_freqs <= 13.0)
    alpha_bg = np.power(10.0, ap_log[alpha_mask])
    pos = np.maximum(fit_psd[alpha_mask] - alpha_bg, 0.0)
    mass = float(pos.sum())
    bg_sum = float(alpha_bg.sum())
    log_excess = float(np.max(np.log10(fit_psd[alpha_mask]) - ap_log[alpha_mask]))
    cog = (float(np.sum(fit_freqs[alpha_mask] * pos) / mass)
           if mass > 0 and bg_sum > 0 and log_excess >= .05 and mass / bg_sum >= .02 else None)
    candidate = alpha_peaks[0] if alpha_peaks else None
    value = source = None
    if np.isfinite(r2) and np.isfinite(mae) and r2 >= .8 and mae <= .2:
        if candidate is not None and candidate[1] >= .2:
            value, source = float(candidate[0]), "peak"
        elif cog is not None:
            value, source = cog, "cog"
    return dict(value=value, source=source, cog_hz=cog, model_r2=r2, model_mae_log10=mae,
                peak_hz=float(candidate[0]) if candidate is not None else None,
                peak_height_log10=float(candidate[1]) if candidate is not None else None,
                peak_sigma_hz=float(candidate[2]) if candidate is not None else None)


def iapf_specparam(freq, density):
    detail = iapf_specparam_details(freq, density)
    return detail["value"] if detail is not None else None


def scalar(algorithm, freq, density, config, *, iapf_spectrum=None):
    if freq is None:
        return None
    if algorithm == "peak_frequency":
        mask = (freq >= config.low_hz) & (freq <= config.high_hz)
        return float(freq[mask][np.argmax(density.mean(axis=0)[mask])]) if mask.any() else None
    if algorithm == "band_ratio":
        try:
            numerator = integrate(freq, density[0], config.numerator_low_hz, config.numerator_high_hz)
            denominator = integrate(freq, density[0], config.denominator_low_hz, config.denominator_high_hz)
            return numerator / denominator if denominator > 0 else None
        except ValueError:
            return None
    if algorithm == "brainbeat":
        return integrate(freq, density[0], 4, 8) / integrate(freq, density[1], 8, 12)
    if algorithm == "theta_beta" and config.frequency_mode == "standard":
        return integrate(freq, density[0], 4, 8) / integrate(freq, density[0], 13, 30)
    peak = iapf_specparam(*(iapf_spectrum if iapf_spectrum is not None else (freq, density)))
    if algorithm == "iapf" or peak is None:
        return peak
    theta = (max(4, peak - 6), peak - 2)
    if algorithm == "theta_beta":
        return integrate(freq, density[0], peak - 6, peak - 4) / integrate(freq, density[0], peak + 2, 30)
    if algorithm == "brainbeat_individualized":
        power = lambda row, a, b: integrate(freq, row, a, b)
        relative_theta = power(density[0], *theta) / (power(density[0], 1, 30) + 1e-20)
        relative_alpha = power(density[1], peak - 2, peak + 2) / (power(density[1], 1, 30) + 1e-20)
        return relative_theta / (relative_alpha + 1e-20)
    raise ValueError(algorithm)


def shares(freq, density):
    bands = [(1, 4), (4, 8), (8, 13), (13, 30), (30, 50)]
    powers = np.array([integrate(freq, density[0], *band) for band in bands])
    return powers / powers.sum()


def faa(pair, fs):
    size = round(2 * fs)
    epochs = []
    for start in range(0, len(pair) - size + 1, round(fs)):
        epoch = pair[start:start + size] - pair[start:start + size].mean(axis=0)
        if np.isfinite(epoch).all() and np.max(np.abs(epoch)) <= 150e-6:
            epochs.append(epoch)
    if len(epochs) < 10:
        return None
    density = np.mean([periodogram(e, fs) for e in epochs], axis=0)
    freq = np.fft.rfftfreq(size, 1 / fs)
    return float(np.log(integrate(freq, density[1], 8, 13))
                 - np.log(integrate(freq, density[0], 8, 13)))
