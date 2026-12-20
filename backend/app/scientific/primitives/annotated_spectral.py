"""Channel-independent Welch measurements with explicit artifact annotations."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.types import TransformPaddingEvidence
from .spectral import SpectralEstimate, welch_segments_psd
from .welch_segment_cache import CachedAnnotatedSegment

_TRANSFORM_PADDING_DICT = TransformPaddingEvidence().as_dict()


def _clipping_mask(values: np.ndarray, finite_all: np.ndarray, min_vals: np.ndarray, max_vals: np.ndarray) -> np.ndarray:
    """Vectorized clipping detector across axis=-2 for 2D (N, C) or 3D (S, N, C)."""
    sample_count = values.shape[-2]
    required = max(
        int(ANALYSIS_CONTRACT["clipping_minimum_samples"]),
        int(np.ceil(sample_count * float(ANALYSIS_CONTRACT["clipping_minimum_ratio"]))),
    )
    if required > sample_count:
        return np.zeros_like(finite_all, dtype=bool)
    at_minimum = np.count_nonzero(values == np.expand_dims(min_vals, axis=-2), axis=-2) >= required
    at_maximum = (max_vals != min_vals) & (
        np.count_nonzero(values == np.expand_dims(max_vals, axis=-2), axis=-2) >= required
    )
    return finite_all & (at_minimum | at_maximum)


def _evaluate_segment_quality_batch(
    segments: np.ndarray,
    artifact_peak_uv: float,
    flatline_ptp_uv: float,
) -> tuple[np.ndarray, ...]:
    seg_finite = np.isfinite(segments)
    seg_all_finite = seg_finite.all(axis=1)
    if seg_finite.all():
        safe_segments = segments
        seg_peak_uv = np.max(np.abs(segments), axis=1) * 1e6
        seg_min = np.min(segments, axis=1)
        seg_max = np.max(segments, axis=1)
    else:
        safe_segments = np.where(seg_finite, segments, 0.0)
        seg_peak_uv = np.max(np.abs(safe_segments), axis=1) * 1e6
        seg_min = np.min(np.where(seg_finite, segments, np.inf), axis=1)
        seg_max = np.max(np.where(seg_finite, segments, -np.inf), axis=1)
    seg_amp_bad = seg_all_finite & (seg_peak_uv > artifact_peak_uv)
    seg_flatline = seg_all_finite & ((seg_max - seg_min) * 1e6 < flatline_ptp_uv)
    seg_clipping = _clipping_mask(segments, seg_all_finite, seg_min, seg_max)
    seg_clean = seg_all_finite & ~seg_amp_bad & ~seg_flatline & ~seg_clipping
    return (
        safe_segments, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, seg_min, seg_max,
    )


def _evaluate_segments_batch(
    segments: np.ndarray,
    sfreq: float,
    low_hz: float,
    high_hz: float,
    artifact_peak_uv: float,
    flatline_ptp_uv: float,
    *,
    workers: int = 1,
) -> tuple[np.ndarray, ...]:
    (
        safe_segments, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, seg_min, seg_max,
    ) = _evaluate_segment_quality_batch(segments, artifact_peak_uv, flatline_ptp_uv)

    grid, all_psd = welch_segments_psd(safe_segments, sfreq, workers=workers)
    freq_mask = (grid >= low_hz) & (grid <= high_hz)
    freqs = grid[freq_mask]
    band_psd = np.ascontiguousarray(all_psd[:, :, freq_mask])
    return (
        freqs, band_psd, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, seg_min, seg_max,
    )


# Limit raw segment staging per call; FFT scratch space is additional.
_SEGMENT_INPUT_BYTES = 4 * 1024 * 1024


def _evaluate_offsets(values, offsets, segment_samples, rate, low, high, peak, flatline):
    """Keep Welch order and reduce only after all segment measurements are assembled."""
    per_segment = segment_samples * values.shape[1] * values.itemsize
    limit = max(1, _SEGMENT_INPUT_BYTES // per_segment)
    for start in range(0, len(offsets), limit):
        batch = offsets[start:start + limit]
        segments = np.stack([values[s:s + segment_samples] for s in batch])
        result = _evaluate_segments_batch(segments, rate, low, high, peak, flatline)
        if start == 0:
            if len(batch) == len(offsets):
                return result
            freqs = result[0]
            outputs = tuple(np.empty((len(offsets), *v.shape[1:]), dtype=v.dtype) for v in result[1:])
        for out, part in zip(outputs, result[1:]):
            out[start:start + len(batch)] = part
        del segments, result
    return (freqs, *outputs)


def estimate_annotated_channel_psd(
    data: np.ndarray,
    sfreq: float,
    *,
    low_hz: float,
    high_hz: float,
    segment_cache: Any = None,
    source_key: tuple[int, tuple[str, ...]] | None = None,
    window_start_sample: int | None = None,
) -> SpectralEstimate:
    """Keep finite artifact-bearing V samples; reject an invalid channel, not its peers."""
    values = np.asarray(data, dtype=np.float64)
    if values.ndim != 2 or not values.shape[1]:
        raise ValueError("Annotated spectrum requires samples by channels")
    n_samples, n_channels = values.shape
    segment_samples = int(round(float(ANALYSIS_CONTRACT["welch_segment_s"]) * sfreq))
    if n_samples < segment_samples:
        raise ValueError("Annotated spectrum requires at least one complete Welch segment")

    overlap = float(ANALYSIS_CONTRACT["welch_segment_overlap"])
    overlap_samples = int(round(segment_samples * overlap))
    step = max(1, int(round(segment_samples * (1.0 - overlap))))
    starts_list = list(range(0, n_samples - segment_samples + 1, step))
    total_segments = len(starts_list)

    artifact_peak_uv = float(ANALYSIS_CONTRACT["artifact_peak_uv"])
    flatline_ptp_uv = float(ANALYSIS_CONTRACT["flatline_peak_to_peak_uv"])

    if segment_cache is not None and source_key is not None and window_start_sample is not None:
        sfreq_f, low_f, high_f = float(sfreq), float(low_hz), float(high_hz)
        keys = [(*source_key, sfreq_f, low_f, high_f, segment_samples, window_start_sample + s) for s in starts_list]
        entries: list[CachedAnnotatedSegment | None] = [segment_cache.get(key) for key in keys]
        missing_positions = [pos for pos, item in enumerate(entries) if item is None]
        if missing_positions:
            (
                freqs, m_psd, m_finite, m_peak, m_amp, m_flat, m_clip, m_clean, m_min, m_max,
            ) = _evaluate_offsets(
                values, [starts_list[pos] for pos in missing_positions], segment_samples,
                sfreq, low_hz, high_hz, artifact_peak_uv, flatline_ptp_uv,
            )
            segment_cache.set_freqs(sfreq_f, low_f, high_f, segment_samples, freqs)
            for idx, pos in enumerate(missing_positions):
                entry = CachedAnnotatedSegment(
                    psd_band=m_psd[idx], all_finite=m_finite[idx], peak_uv=m_peak[idx],
                    amp_bad=m_amp[idx], flatline=m_flat[idx], clipping=m_clip[idx],
                    clean=m_clean[idx], min_vals=m_min[idx], max_vals=m_max[idx],
                )
                segment_cache.put(keys[pos], entry)
                entries[pos] = entry
        else:
            freqs = segment_cache.get_freqs(sfreq_f, low_f, high_f, segment_samples)
            if freqs is None:
                grid = np.fft.rfftfreq(segment_samples, 1.0 / sfreq_f)
                freqs = grid[(grid >= low_f) & (grid <= high_f)]
        cached = [item for item in entries if item is not None]
        band_psd = np.stack([item.psd_band for item in cached], axis=0)
        seg_all_finite = np.stack([item.all_finite for item in cached], axis=0)
        seg_peak_uv = np.stack([item.peak_uv for item in cached], axis=0)
        seg_amp_bad = np.stack([item.amp_bad for item in cached], axis=0)
        seg_flatline = np.stack([item.flatline for item in cached], axis=0)
        seg_clipping = np.stack([item.clipping for item in cached], axis=0)
        seg_clean = np.stack([item.clean for item in cached], axis=0)
        seg_min = np.stack([item.min_vals for item in cached], axis=0)
        seg_max = np.stack([item.max_vals for item in cached], axis=0)
    else:
        (
            freqs, band_psd, seg_all_finite, seg_peak_uv, seg_amp_bad,
            seg_flatline, seg_clipping, seg_clean, seg_min, seg_max,
        ) = _evaluate_offsets(
            values, starts_list, segment_samples, sfreq, low_hz, high_hz, artifact_peak_uv, flatline_ptp_uv,
        )

    # Whole-window quality: derive from segment stats when segments tile [0, n_samples) and all are finite.
    if starts_list[-1] + segment_samples == n_samples and bool(seg_all_finite.all()):
        full_all_finite = np.ones(n_channels, dtype=bool)
        full_non_finite_counts = np.zeros(n_channels, dtype=int)
        full_peak_uv = np.max(seg_peak_uv, axis=0)
        full_min = np.min(seg_min, axis=0)
        full_max = np.max(seg_max, axis=0)
        full_amp_bad = full_peak_uv > artifact_peak_uv
        full_flatline = (full_max - full_min) * 1e6 < flatline_ptp_uv
        full_clipping = _clipping_mask(values, full_all_finite, full_min, full_max)
    else:
        full_finite = np.isfinite(values)
        full_all_finite = full_finite.all(axis=0)
        full_non_finite_counts = np.count_nonzero(~full_finite, axis=0)
        full_min = np.min(values, axis=0, where=full_finite, initial=np.inf)
        full_max = np.max(values, axis=0, where=full_finite, initial=-np.inf)
        full_peak_uv = np.maximum(np.abs(full_min), np.abs(full_max)) * 1e6
        full_peak_uv[full_non_finite_counts == n_samples] = 0.0
        full_amp_bad = full_all_finite & (full_peak_uv > artifact_peak_uv)
        full_flatline = full_all_finite & ((full_max - full_min) * 1e6 < flatline_ptp_uv)
        full_clipping = _clipping_mask(values, full_all_finite, full_min, full_max)

    accepted_counts = np.sum(seg_all_finite, axis=0)  # (C,)
    clean_counts = np.sum(seg_clean, axis=0)  # (C,)
    weighted_sum = np.einsum("scf,sc->cf", band_psd, seg_all_finite.astype(np.float64))

    densities = np.full((n_channels, freqs.size), np.nan, dtype=np.float64)
    valid_channels = accepted_counts > 0
    if np.any(valid_channels):
        averaged = weighted_sum[valid_channels] / accepted_counts[valid_channels, None]
        density = np.maximum(averaged, 1e-20)
        density[np.all(averaged == 0.0, axis=1)] = 0.0
        densities[valid_channels] = density

    welch_meta = {
        "segment_s": float(ANALYSIS_CONTRACT["welch_segment_s"]),
        "segment_samples": segment_samples,
        "overlap_fraction": overlap,
        "overlap_samples": overlap_samples,
        "step_s": float(ANALYSIS_CONTRACT["welch_step_s"]),
        "window": str(ANALYSIS_CONTRACT["welch_window"]),
        "scaling": str(ANALYSIS_CONTRACT["welch_scaling"]),
    }

    qualities: list[dict[str, object]] = []
    all_reasons: list[str] = []
    for index in range(n_channels):
        win_reasons: list[str] = []
        if not full_all_finite[index]:
            win_reasons.append("non_finite")
        else:
            if full_amp_bad[index]:
                win_reasons.append("amplitude_threshold")
            if full_flatline[index]:
                win_reasons.append("flatline")
            if full_clipping[index]:
                win_reasons.append("clipping")

        seg_reasons: list[str] = []
        if np.any(~seg_all_finite[:, index]):
            seg_reasons.append("non_finite")
        if np.any(seg_amp_bad[:, index]):
            seg_reasons.append("amplitude_threshold")
        if np.any(seg_flatline[:, index]):
            seg_reasons.append("flatline")
        if np.any(seg_clipping[:, index]):
            seg_reasons.append("clipping")

        channel_reasons = list(dict.fromkeys((*win_reasons, *seg_reasons)))
        all_reasons.extend(channel_reasons)

        clean_ep = int(clean_counts[index])
        clean_ratio = clean_ep / total_segments
        non_finite_n = int(full_non_finite_counts[index])
        seg_gap_detected = bool(np.any(~seg_all_finite[:, index]))
        full_gap_detected = non_finite_n > 0

        finite_seg_peaks = seg_peak_uv[seg_all_finite[:, index], index]
        ev_peak_uv = float(np.max(finite_seg_peaks)) if finite_seg_peaks.size else None
        spec_evidence = {
            "schema_version": "spectral-window-evidence-v1",
            "welch": welch_meta,
            "gap": {
                "detected": seg_gap_detected,
                "policy": "reject",
                "missing_samples": 0,
                "non_finite_samples": non_finite_n,
                "imputed": False,
            },
            "transform_padding": _TRANSFORM_PADDING_DICT,
            "amplitude": {
                "peak_uv": ev_peak_uv,
                "threshold_uv": artifact_peak_uv,
                "exceeded_uv": max(0.0, ev_peak_uv - artifact_peak_uv) if ev_peak_uv is not None else None,
                "exceeded": ev_peak_uv is not None and ev_peak_uv > artifact_peak_uv,
            },
        }
        win_peak_uv: float | None = float(full_peak_uv[index]) if full_all_finite[index] else None
        if not valid_channels[index]:
            qualities.append({
                "status": "unavailable",
                "reasons": channel_reasons,
                "gap": {
                    "detected": full_gap_detected,
                    "policy": "reject",
                    "missing_samples": 0,
                    "non_finite_samples": non_finite_n,
                    "imputed": False,
                },
                "peak_uv": win_peak_uv,
                "clean_segments": clean_ep,
                "total_segments": total_segments,
                "clean_ratio": clean_ratio,
                "evidence": spec_evidence,
            })
            continue

        if win_peak_uv is None:
            finite_vals = values[full_finite[:, index], index]
            win_peak_uv = float(np.max(np.abs(finite_vals)) * 1e6) if finite_vals.size else None
        quality_entry: dict[str, object] = {
            "status": "warning" if channel_reasons else "clean",
            "reasons": channel_reasons,
            "peak_uv": win_peak_uv,
            "clean_segments": clean_ep,
            "total_segments": total_segments,
            "clean_ratio": clean_ratio,
            "evidence": spec_evidence,
        }
        if full_gap_detected:
            quality_entry["gap"] = {
                "detected": True,
                "policy": "reject",
                "missing_samples": 0,
                "non_finite_samples": non_finite_n,
                "imputed": False,
            }
        qualities.append(quality_entry)

    clean_min = min(int(item["clean_segments"]) for item in qualities)
    return SpectralEstimate(
        freqs,
        densities,
        clean_min / total_segments,
        clean_min,
        total_segments,
        None,
        tuple(dict.fromkeys(all_reasons)),
        evidence={
            "schema_version": "channel-spectral-quality-v1",
            "quality_policy": "per_channel_annotation",
            "channel_quality": qualities,
            "artifact_peak_uv": ANALYSIS_CONTRACT["artifact_peak_uv"],
            "aggregation": "minimum_channel_clean_ratio",
        },
    )
