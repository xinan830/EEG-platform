"""Paired quality evidence. Missing or rejected samples never become display zeros."""
from __future__ import annotations

import numpy as np

from .quality_spectrum import finite_spectrum
from .signal_quality_dictionary import BRIDGING_CORR_THRESHOLD


def rms_uv(values):
    if values.size < 2:
        return None
    return float(np.sqrt(np.mean(np.square(values))) * 1e6)


def paired_changes(raw, proc, common):
    if proc is None or np.count_nonzero(common) < 2:
        return None, None
    a, b = raw[common], proc[common]
    return rms_uv(b) - rms_uv(a), float((np.ptp(b) - np.ptp(a)) * 1e6)


def quality_preview(channel, raw, processed, rate, rejected):
    def trace(samples):
        return [float(v * 1e6) if np.isfinite(v) else None for v in samples]

    after = np.full_like(raw, np.nan) if processed is None else np.where(rejected, np.nan, processed)
    valid = np.isfinite(raw) & np.isfinite(after)
    size = int(round(rate * 2))
    curves = [finite_spectrum(np.where(valid, values, np.nan), rate, size, size - size // 2)
              for values in (raw, after)]
    def mean_uv(values):
        finite = values[np.isfinite(values)]
        return float(finite.mean() * 1e6) if finite.size else None

    data = dict(channel=channel, raw_uv=trace(raw), processed_uv=trace(after),
                raw_mean_uv=mean_uv(raw), processed_mean_uv=mean_uv(after),
                freq_hz=[], raw_psd_uv2_hz=[], processed_psd_uv2_hz=[])
    if curves[0] is None or curves[1] is None:
        data["spectrum_reason"] = "NO_PROCESSED_COMPARISON" if processed is None else "INSUFFICIENT_SAMPLES"
    else:
        freq, first = curves[0]
        show = freq <= 80
        data.update(freq_hz=freq[show].tolist(), raw_psd_uv2_hz=(first[show] * 1e12).tolist(),
                    processed_psd_uv2_hz=(curves[1][1][show] * 1e12).tolist())
    return data


def correlation(a, b):
    if len(a) < 64 or min(np.std(a), np.std(b)) <= 1e-12:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def bridge_evidence(a, b, processed_a, processed_b, size, step, xyz_a, xyz_b):
    valid = np.isfinite(a) & np.isfinite(b)
    out = {"difference_std_uv": float(np.std(a[valid] - b[valid]) * 1e6) if valid.any() else None}
    if xyz_a is not None and xyz_b is not None:
        out["template_distance_mm"] = float(np.linalg.norm(np.subtract(xyz_a, xyz_b)) * 1000)
    if processed_a is not None and processed_b is not None:
        mask = valid & np.isfinite(processed_a) & np.isfinite(processed_b)
        out["common_raw_r"] = correlation(a[mask], b[mask])
        out["processed_r"] = correlation(processed_a[mask], processed_b[mask])
    # Vectorized blocks avoid materializing a full recording of overlapping windows.
    hits = total = 0
    if len(a) >= size:
        x, y = (np.lib.stride_tricks.sliding_window_view(v, size)[::step] for v in (a, b))
        for start in range(0, len(x), 64):
            left, right = x[start:start + 64], y[start:start + 64]
            ok = np.isfinite(left).all(axis=1) & np.isfinite(right).all(axis=1)
            left, right = left[ok], right[ok]
            left -= left.mean(axis=1, keepdims=True)
            right -= right.mean(axis=1, keepdims=True)
            denom = np.linalg.norm(left, axis=1) * np.linalg.norm(right, axis=1)
            use = denom > 0
            total += int(use.sum())
            hits += int((np.abs((left * right).sum(axis=1)[use] / denom[use]) >= BRIDGING_CORR_THRESHOLD).sum())
    out["persistent_ratio"] = hits / total if total else None
    return out
