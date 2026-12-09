"""Batch chunked dynamic execution helper for PsdAlgorithm."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import (
    AlgorithmFailure,
    AlgorithmInputs,
    AlgorithmStructuredSeriesResult,
    StructuredSeriesWindow,
)
from app.scientific.contracts import SampleRange
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.quality import SpectralQualityGateError


def execute_psd_dynamic_batch(
    algo: Any,
    inputs: AlgorithmInputs,
    config: Any,
    frames: list[Any],
    *,
    window_s: float,
    step_s: float,
    frequencies: np.ndarray,
    trend_low_hz: float,
    trend_high_hz: float,
) -> AlgorithmStructuredSeriesResult:
    """Execute PsdAlgorithm.execute_dynamic using shared chunked annotated spectra."""
    n_windows = len(frames)
    n_channels = len(inputs.channels)
    sfreq = float(inputs.sfreq_hz)
    total_samples = int(round(inputs.duration_s * sfreq))

    rows: list[np.ndarray | None] = [None] * n_windows
    band_share_rows: list[np.ndarray | None] = [None] * n_windows
    windows: list[StructuredSeriesWindow | None] = [None] * n_windows
    uncached_indices: list[int] = []
    uncached_bounds: list[tuple[int, int]] = []
    filter_low, filter_high = (float(v) for v in ANALYSIS_CONTRACT["bandpass_hz"])
    trace_meta = {
        "filter_frequency_range_hz": {"low_hz": filter_low, "high_hz": filter_high},
        "output_frequency_range_hz": {"low_hz": float(trend_low_hz), "high_hz": float(trend_high_hz)},
    }

    exec_ctx = inputs.execution_context
    has_cache = (
        exec_ctx is not None
        and hasattr(exec_ctx, "cached_window")
        and not (
            hasattr(exec_ctx, "_cached_window_provider")
            and getattr(exec_ctx, "_cached_window_provider", None) is None
        )
    )
    cached_hits = 0
    for idx, frame in enumerate(frames):
        sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, sfreq)
        if has_cache:
            try:
                cached = exec_ctx.cached_window(sample_range.start_sample, sample_range.end_sample, acquire_on_miss=False)
            except TypeError:
                cached = exec_ctx.cached_window(sample_range.start_sample, sample_range.end_sample)
        else:
            cached = None
        if cached is not None:
            cached_hits += 1
            if cached.state == "ready":
                rows[idx] = np.asarray(cached.arrays["psd"], dtype=float)
                band_share_rows[idx] = np.asarray(cached.arrays["band_share"], dtype=float)
                windows[idx] = StructuredSeriesWindow.model_construct(
                    start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                    start_s=frame.window_start_s, end_s=frame.window_end_s,
                    state=frame.state, quality=cached.quality, failure=None,
                    evidence=dict(cached.evidence), provenance={},
                )
            elif cached.state == "rejected":
                qual = dict((cached.failure or {}).get("details", {}))
                rows[idx] = np.full((n_channels, frequencies.size), np.nan, dtype=float)
                band_share_rows[idx] = np.full((n_channels, 5), np.nan, dtype=float)
                windows[idx] = StructuredSeriesWindow.model_construct(
                    start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                    start_s=frame.window_start_s, end_s=frame.window_end_s,
                    state="Rejected", quality="gate_failed",
                    failure=AlgorithmFailure(code="PSD_WINDOW_QUALITY_GATE_FAILED", message="当前动态窗口未通过 PSD 质量门", detail=qual),
                    evidence={"source_quality": qual, "spectral_evidence": dict(qual.get("evidence", {}))},
                    provenance={},
                )
            else:
                msg = (cached.failure or {}).get("message", "cached PSD window unavailable")
                rows[idx] = np.full((n_channels, frequencies.size), np.nan, dtype=float)
                band_share_rows[idx] = np.full((n_channels, 5), np.nan, dtype=float)
                windows[idx] = StructuredSeriesWindow.model_construct(
                    start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                    start_s=frame.window_start_s, end_s=frame.window_end_s,
                    state="Unavailable", quality="unavailable",
                    failure=AlgorithmFailure(code="PSD_WINDOW_UNAVAILABLE", message=str(msg)),
                    evidence={}, provenance={},
                )
            continue
        sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, sfreq)
        start_s_idx = sample_range.start_sample
        end_s_idx = min(total_samples, sample_range.end_sample)
        uncached_indices.append(idx)
        uncached_bounds.append((start_s_idx, end_s_idx))

    if cached_hits and exec_ctx is not None and hasattr(exec_ctx, "advance_completed"):
        exec_ctx.advance_completed(cached_hits)

    if uncached_bounds:
        try:
            for chunk in inputs.payload.iter_batch_annotated_spectra(
                uncached_bounds, channels=list(inputs.channels),
                filter_low_hz=filter_low, filter_high_hz=filter_high,
                output_low_hz=trend_low_hz, output_high_hz=trend_high_hz,
                notch_hz=config.notch_hz,
            ):
                if not np.array_equal(frequencies, chunk.freqs):
                    raise ValueError("PSD 动态窗口返回的频率轴与本次 Welch 合同不一致")
                valid_mask = chunk.spectra.valid_channels
                if np.any(valid_mask):
                    flat_shares = algo._band_shares(chunk.freqs, chunk.psd[valid_mask])
                else:
                    flat_shares = np.empty((0, 5), dtype=float)
                flat_pos = 0
                for local_w in range(chunk.stop_index - chunk.start_index):
                    global_idx = uncached_indices[chunk.start_index + local_w]
                    frame = frames[global_idx]
                    sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, sfreq)
                    s_sample, e_sample = uncached_bounds[chunk.start_index + local_w]
                    source_quality, spectral_evidence, channel_quality = chunk.build_window_evidence(
                        local_w, s_sample, e_sample,
                    )
                    row = np.full((n_channels, frequencies.size), np.nan, dtype=float)
                    band_share = np.full((n_channels, 5), np.nan, dtype=float)
                    for c_idx in range(n_channels):
                        if valid_mask[local_w, c_idx]:
                            row[c_idx] = chunk.psd[local_w, c_idx]
                            band_share[c_idx] = flat_shares[flat_pos]
                            flat_pos += 1
                    sq_out = {
                        "clean_segments": source_quality["clean_epochs"],
                        "total_segments": source_quality["total_epochs"],
                        "clean_ratio": source_quality["signal_quality"],
                        "gate_failed": source_quality["gate_failed"],
                        "rejected_reasons": list(source_quality["rejected_reasons"]),
                    }
                    if isinstance(spectral_evidence.get("amplitude"), dict):
                        sq_out["amplitude"] = spectral_evidence["amplitude"]
                    ordered_cq = {ch: dict(channel_quality[ch]) for ch in inputs.channels}
                    all_unavail = all(item.get("status") == "unavailable" for item in ordered_cq.values())
                    if all_unavail:
                        quality = "unavailable"
                        state = "Unavailable"
                        failure = AlgorithmFailure(
                            code="PSD_WINDOW_CHANNELS_UNAVAILABLE",
                            message="当前动态窗口的所有请求通道均不可用",
                        )
                    else:
                        quality = "clean" if all(item.get("status") == "clean" for item in ordered_cq.values()) else "partial"
                        state = frame.state
                        failure = None
                    evidence = {
                        "source_quality": sq_out,
                        "spectral_evidence": spectral_evidence,
                        "calculation_trace": trace_meta,
                        "extensions": {"channel_quality": {"by_channel": ordered_cq}},
                    }
                    rows[global_idx] = row
                    band_share_rows[global_idx] = band_share
                    windows[global_idx] = StructuredSeriesWindow.model_construct(
                        start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                        start_s=frame.window_start_s, end_s=frame.window_end_s,
                        state=state, quality=quality, failure=failure, evidence=evidence, provenance={},
                    )
                if exec_ctx is not None and hasattr(exec_ctx, "advance_completed"):
                    exec_ctx.advance_completed(chunk.stop_index - chunk.start_index)
        except SpectralQualityGateError as exc:
            rejected_count = 0
            for global_idx in uncached_indices:
                if windows[global_idx] is not None:
                    continue
                frame = frames[global_idx]
                sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, sfreq)
                rows[global_idx] = np.full((n_channels, frequencies.size), np.nan, dtype=float)
                band_share_rows[global_idx] = np.full((n_channels, 5), np.nan, dtype=float)
                windows[global_idx] = StructuredSeriesWindow.model_construct(
                    start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                    start_s=frame.window_start_s, end_s=frame.window_end_s,
                    state="Rejected", quality="gate_failed",
                    failure=AlgorithmFailure(code="PSD_WINDOW_QUALITY_GATE_FAILED", message="当前动态窗口未通过 PSD 质量门", detail=dict(exc.quality)),
                    evidence={"source_quality": dict(exc.quality), "spectral_evidence": dict(exc.quality.get("evidence", {}))},
                    provenance={},
                )
                rejected_count += 1
            if rejected_count and exec_ctx is not None and hasattr(exec_ctx, "advance_completed"):
                exec_ctx.advance_completed(rejected_count)

    final_rows = [r for r in rows if r is not None]
    final_shares = [s for s in band_share_rows if s is not None]
    final_windows = [w for w in windows if w is not None]
    state_values = {window.state for window in final_windows}
    overall = "clean" if state_values == {"Complete"} else "partial"
    return AlgorithmStructuredSeriesResult(
        output_kind="frequency_series", channel_order=list(inputs.channels),
        axes={"frequency_hz": frequencies}, axis_units={"frequency_hz": "Hz"},
        arrays={"psd": np.stack(final_rows), "band_share": np.stack(final_shares)},
        array_units={"psd": "V^2/Hz", "band_share": "ratio"},
        windows=final_windows,
        requested_range={"start_s": config.start_s, "end_s": config.end_s},
        actual_range={"start_s": final_windows[0].start_s, "end_s": final_windows[-1].end_s},
        quality=overall,
        evidence={
            "source_quality": {}, "spectral_evidence": {},
            "calculation_trace": {
                "algorithm": "welch_psd", "window_s": window_s, "step_s": step_s,
                "filter_frequency_range_hz": {"low_hz": filter_low, "high_hz": filter_high},
                "output_frequency_range_hz": {"low_hz": 1.0, "high_hz": 50.0},
                "trend_frequency_range_hz": [float(trend_low_hz), float(trend_high_hz)],
                **algo._band_share_trace(),
            },
        },
    )
