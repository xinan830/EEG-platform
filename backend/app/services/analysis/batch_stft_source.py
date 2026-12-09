"""Chunked multi-core batched bounded-context STFT execution engine."""

from __future__ import annotations

import inspect
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from scipy import signal

from app.algorithm_runtime.contracts import AlgorithmFailure, AlgorithmInputs
from app.algorithms.stft.evidence import window_evidence, window_provenance
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.preprocessing import (
    ArtifactRejectionSpec,
    ArtifactRemovalSpec,
    BadChannelSpec,
    OfflinePreprocessingSpec,
    ScientificFilterSpec,
)
from app.scientific.contracts.spectrogram import density_uv_to_db, stft_context_s
from app.scientific.primitives import _evaluate_segment_quality_batch, default_scientific_workers
from app.scientific.quality import evaluate_spectral_window
from app.services.analysis.analysis_input_validation import validate_recording_analysis_input
from app.services.analysis.batch_stft_evidence import (
    BatchStftWindowResult,
    build_preprocessing_evidence,
    build_stft_row_quality,
    build_window_payload_meta,
    can_use_batch_stft,
    gap_failure,
    quality_failure,
    welch_gate_failure,
)
from app.services.analysis.spectrogram_source import FREQUENCY_BANDS

_READ_CHUNK_SAMPLES = 1_000_000


def _process_stft_batch(
    batch_items: list[tuple[int, int, int, float, float, str]],
    raw_1d: np.ndarray,
    min_read_start: int,
    context_samples: int,
    session_sample_count: int,
    sfreq: float,
    channel_name: str,
    low_hz: float,
    high_hz: float,
    notch_hz: float | None,
    output_low: float,
    output_high: float,
    spec_low: float,
    spec_high: float,
    context_s: float,
    notch_coeffs: tuple[np.ndarray, np.ndarray] | None,
    sos: np.ndarray,
    resolved_spec_ev: dict[str, Any],
    montage_id: str,
    montage_fingerprint: str,
    unavailable_intervals: list[dict[str, Any]],
) -> list[BatchStftWindowResult]:
    segment_samples = int(round(4.0 * sfreq))
    stft_step = int(round(1.0 * sfreq))
    welch_overlap = float(ANALYSIS_CONTRACT["welch_segment_overlap"])
    overlap_samples = int(round(segment_samples * welch_overlap))
    welch_step = max(1, int(round(segment_samples * (1.0 - welch_overlap))))
    minimum_clean_ratio = float(ANALYSIS_CONTRACT["minimum_clean_epoch_ratio"])
    artifact_peak_uv = float(ANALYSIS_CONTRACT["artifact_peak_uv"])
    flatline_ptp_uv = float(ANALYSIS_CONTRACT["flatline_peak_to_peak_uv"])

    # Group items by (read_len, offset, target_len) for vectorized 2D filtering + FFT
    groups: dict[tuple[int, int, int], list[tuple[int, int, int, int, int, float, float, str]]] = {}
    out_results: dict[int, BatchStftWindowResult] = {}

    for idx, start_idx, stop_idx, ws, we, planned_state in batch_items:
        start_idx = min(start_idx, session_sample_count)
        stop_idx = min(stop_idx, session_sample_count)
        if stop_idx <= start_idx or stop_idx - start_idx < segment_samples:
            failure = AlgorithmFailure(
                code="STFT_WINDOW_UNAVAILABLE",
                message="窗口短于 STFT 所需的 4 秒数据",
            )
            out_results[idx] = BatchStftWindowResult(
                idx, start_idx, stop_idx, ws, we, "Unavailable", "unavailable",
                failure, {"calculation_trace": {"inner_valid_count": 0}}, {}, None, None,
            )
            continue
        r_start = max(0, start_idx - context_samples)
        r_end = min(session_sample_count, stop_idx + context_samples)
        offset = start_idx - r_start
        t_len = stop_idx - start_idx
        r_len = r_end - r_start
        rel_start, rel_end = r_start - min_read_start, r_end - min_read_start
        window_slice = raw_1d[rel_start:rel_end]
        overlaps = [
            iv for iv in unavailable_intervals
            if iv["start_sample"] < r_end and iv["end_sample"] > r_start
        ]
        if overlaps or not np.isfinite(window_slice).all():
            prep_ev = build_preprocessing_evidence(
                context_s=context_s, context_samples=context_samples,
                read_start=r_start, read_end=r_end, start_idx=start_idx, stop_idx=stop_idx,
                channel_name=channel_name, resolved_spec_ev=resolved_spec_ev,
            )
            failure, ev = gap_failure(prep_ev, overlaps)
            out_results[idx] = BatchStftWindowResult(
                idx, start_idx, stop_idx, ws, we, "Rejected", "gate_failed", failure, ev, {}, None, None,
            )
            continue
        groups.setdefault((r_len, offset, t_len), []).append(
            (idx, start_idx, stop_idx, r_start, r_end, ws, we, planned_state)
        )

    for (r_len, offset, t_len), members in groups.items():
        g_count = len(members)
        stacked = np.empty((g_count, r_len), dtype=np.float64)
        for m_i, item in enumerate(members):
            r_start = item[3]
            stacked[m_i] = raw_1d[r_start - min_read_start:r_start - min_read_start + r_len]

        filtered = signal.filtfilt(notch_coeffs[0], notch_coeffs[1], stacked, axis=1) if notch_coeffs is not None else stacked
        filtered = signal.sosfiltfilt(sos, filtered, axis=1)
        targets = np.ascontiguousarray(filtered[:, offset:offset + t_len], dtype=np.float64)

        starts = np.arange(0, t_len - segment_samples + 1, stft_step, dtype=int)
        n_segs = len(starts)
        # Strided view: (G, n_segs, segment_samples, 1) -> reshape (G * n_segs, segment_samples, 1)
        win_views = np.lib.stride_tricks.sliding_window_view(targets, segment_samples, axis=1)[:, starts, :]
        segs_3d = np.ascontiguousarray(win_views.reshape(g_count * n_segs, segment_samples, 1), dtype=np.float64)

        (
            safe_segs_3d, seg_all_finite, seg_peak_uv, seg_amp_bad,
            seg_flatline, seg_clipping, seg_clean, _, _,
        ) = _evaluate_segment_quality_batch(segs_3d, artifact_peak_uv, flatline_ptp_uv)
        fft_freqs = np.fft.rfftfreq(segment_samples, 1.0 / sfreq)
        output_mask = (fft_freqs >= output_low) & (fft_freqs <= output_high)
        n_out_freqs = int(np.count_nonzero(output_mask))
        if not n_out_freqs:
            raise ValueError("请求的 STFT 频率范围没有可用频率点")
        centered = safe_segs_3d[:, :, 0] - np.mean(safe_segs_3d[:, :, 0], axis=1, keepdims=True)
        centered -= np.mean(centered, axis=1, keepdims=True)
        window = signal.get_window("hann", segment_samples)
        transformed = np.fft.rfft(centered * window[None, :], axis=1)
        density = np.abs(transformed) ** 2 / (sfreq * np.sum(window ** 2))
        density[:, 1:-1 if segment_samples % 2 == 0 else None] *= 2.0
        band_psd_out = np.ascontiguousarray(density[:, output_mask]).reshape(
            g_count, n_segs, n_out_freqs,
        )

        fin_g = seg_all_finite[:, 0].reshape(g_count, n_segs)
        peak_g = seg_peak_uv[:, 0].reshape(g_count, n_segs)
        amp_g = seg_amp_bad[:, 0].reshape(g_count, n_segs)
        flat_g = seg_flatline[:, 0].reshape(g_count, n_segs)
        clip_g = seg_clipping[:, 0].reshape(g_count, n_segs)
        clean_g = seg_clean[:, 0].reshape(g_count, n_segs)

        welch_indices = list(range(0, t_len - segment_samples + 1, welch_step))
        can_reuse_welch = (welch_step % stft_step) == 0

        for m_i, (idx, start_idx, stop_idx, r_start, r_end, ws, we, planned_state) in enumerate(members):
            actual_start = start_idx / sfreq
            target_2d = targets[m_i][:, None]
            prep_ev = build_preprocessing_evidence(
                context_s=context_s, context_samples=context_samples,
                read_start=r_start, read_end=r_end, start_idx=start_idx, stop_idx=stop_idx,
                channel_name=channel_name, resolved_spec_ev=resolved_spec_ev,
            )
            if can_reuse_welch:
                w_seg_indices = [w_off // stft_step for w_off in welch_indices]
                w_clean_count = int(clean_g[m_i, w_seg_indices].sum())
                w_total = len(w_seg_indices)
            else:
                checks = [evaluate_spectral_window(target_2d[s:s + segment_samples], segment_samples) for s in welch_indices]
                w_clean_count = sum(1 for c in checks if c.status == "clean")
                w_total = len(checks)
            w_ratio = (w_clean_count / w_total) if w_total else 0.0
            if w_clean_count == 0 or w_ratio < minimum_clean_ratio:
                checks = [evaluate_spectral_window(target_2d[s:s + segment_samples], segment_samples) for s in welch_indices]
                rej_reasons = tuple(dict.fromkeys(r for c in checks for r in c.reasons)) or (("missing_samples",) if not checks else ())
                failure, ev = welch_gate_failure(
                    checks, segment_samples, overlap_samples, target_2d, rej_reasons, w_clean_count, w_total, prep_ev,
                )
                out_results[idx] = BatchStftWindowResult(
                    idx, start_idx, stop_idx, ws, we, "Rejected", "gate_failed", failure, ev, {}, None, None,
                )
                continue

            row_quality, bad_rows = build_stft_row_quality(
                starts, fin_g[m_i], amp_g[m_i], flat_g[m_i], clip_g[m_i], peak_g[m_i],
                target_2d, segment_samples, sfreq, actual_start,
            )

            linear_v = band_psd_out[m_i].copy()
            db_vals = density_uv_to_db(linear_v * 1e12)
            payload_meta = build_window_payload_meta(
                row_quality=row_quality, bad_rows=bad_rows, n_segs=n_segs,
                output_low=output_low, output_high=output_high, low_hz=low_hz, high_hz=high_hz,
                notch_hz=notch_hz, prep_ev=prep_ev, channel_name=channel_name,
                start_idx=start_idx, stop_idx=stop_idx, sfreq=sfreq,
                montage_id=montage_id, montage_fingerprint=montage_fingerprint,
            )
            ev = window_evidence(payload_meta, valid_count=n_segs - bad_rows)
            prov = window_provenance(
                payload_meta, start_s=ws, end_s=we, source_channel=channel_name, analysis_state=planned_state,
            )
            if bad_rows > 0:
                linear_v[:] = np.nan
                db_vals[:] = np.nan
                out_results[idx] = BatchStftWindowResult(
                    idx, start_idx, stop_idx, ws, we, "Rejected", "gate_failed",
                    quality_failure(ev["source_quality"]), ev, prov, None, None,
                )
            else:
                out_results[idx] = BatchStftWindowResult(
                    idx, start_idx, stop_idx, ws, we, planned_state, "clean",
                    None, ev, prov, linear_v, db_vals,
                )

    return [out_results[item[0]] for item in batch_items]


def iter_batch_stft_frames(
    inputs: AlgorithmInputs,
    config: Any,
    uncached_items: list[tuple[int, int, int, float, float, str]],
    *,
    batch_size: int = 256,
):
    """Single-open, multi-core batched STFT execution yielding BatchStftWindowResult lists."""
    if not uncached_items:
        return
    ctx = inputs.payload
    recordings = ctx._recordings
    recording = ctx._recording
    exec_ctx = inputs.execution_context
    check_cancelled = exec_ctx.check_cancelled if exec_ctx is not None else None
    low_hz = float(ANALYSIS_CONTRACT["bandpass_hz"][0])
    high_hz = float(ANALYSIS_CONTRACT["bandpass_hz"][1])
    output_low = float(config.low_hz)
    output_high = float(config.high_hz)
    notch_hz = config.notch_hz
    context_s = stft_context_s(low_hz)

    norm_bad = (
        ctx._bad_channel_spec.normalized()
        if getattr(ctx, "_bad_channel_spec", None) is not None else BadChannelSpec()
    )
    open_kwargs: dict[str, Any] = {}
    sig = inspect.signature(recordings.open_access_session)
    if "verify_content_hash" in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    ):
        open_kwargs["verify_content_hash"] = False
    if norm_bad.is_active:
        open_kwargs["bad_channel_spec"] = norm_bad

    montage_id, montage_fingerprint = ctx.signal_source_identity()
    unavailable_intervals: list[dict[str, Any]] = []

    with recordings.open_access_session(recording, **open_kwargs) as session:
        sfreq = float(session.sampling_rate_hz)
        sample_count = int(session.sample_count)
        context_samples = int(np.ceil(context_s * sfreq))
        if notch_hz is not None and notch_hz >= sfreq / 2.0:
            raise ValueError("陷波频率必须低于奈奎斯特频率")
        min_start_s = min(item[3] for item in uncached_items)
        max_end_s = max(item[4] for item in uncached_items)
        validate_recording_analysis_input(
            sample_count / sfreq, sfreq, session.channel_names,
            float(min_start_s), float(max_end_s), [inputs.channel],
            frequency_range=(low_hz, max(high_hz, output_high)),
        )
        min_read = max(0, min(item[1] for item in uncached_items) - context_samples)
        max_read = min(sample_count, max(item[2] for item in uncached_items) + context_samples)
        raw_1d = np.empty(max_read - min_read, dtype=np.float64)
        pos = min_read
        while pos < max_read:
            if check_cancelled is not None:
                check_cancelled()
            end_pos = min(max_read, pos + _READ_CHUNK_SAMPLES)
            block = session.read_samples(pos, end_pos, (inputs.channel,), check_cancelled=check_cancelled)
            raw_1d[pos - min_read:end_pos - min_read] = block.values_v[:, 0]
            for item in block.unavailable_intervals:
                unavailable_intervals.append({
                    "start_sample": item.start_sample,
                    "end_sample": item.end_sample,
                    "reason": item.reason,
                    "channels": list(item.channels),
                })
            pos = end_pos

    resolved_spec = OfflinePreprocessingSpec(
        filter_spec=ScientificFilterSpec(
            low_hz=low_hz, high_hz=high_hz,
            notch_hz=None if notch_hz is None else float(notch_hz),
            filter_phase="zero_phase", scope="bounded_window_with_finite_context",
        ),
        bad_channels=norm_bad,
        artifact_rejection=ArtifactRejectionSpec(),
        artifact_removal=ArtifactRemovalSpec(),
    ).validate(sfreq)
    resolved_spec_ev = resolved_spec.to_evidence()

    notch_coeffs = (
        signal.iirnotch(float(notch_hz), resolved_spec.filter_spec.notch_q, fs=sfreq)
        if notch_hz is not None else None
    )
    sos = signal.butter(
        int(ANALYSIS_CONTRACT["bandpass_prototype_order"]),
        [low_hz, high_hz], btype="bandpass", fs=sfreq, output="sos",
    )
    spec_low = min(output_low, min(edges[0] for edges in FREQUENCY_BANDS.values()))
    spec_high = min(max(output_high, max(edges[1] for edges in FREQUENCY_BANDS.values())), np.nextafter(sfreq / 2.0, 0.0))

    batches = [uncached_items[i:i + batch_size] for i in range(0, len(uncached_items), batch_size)]
    workers = min(default_scientific_workers(), len(batches))
    args_common = (
        raw_1d, min_read, context_samples, sample_count, sfreq, inputs.channel,
        low_hz, high_hz, notch_hz, output_low, output_high, spec_low, spec_high,
        context_s, notch_coeffs, sos, resolved_spec_ev, montage_id, montage_fingerprint,
        unavailable_intervals,
    )
    if workers >= 2:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="stft-batch") as pool:
            for offset in range(0, len(batches), workers):
                if check_cancelled is not None:
                    check_cancelled()
                lease_factory = getattr(exec_ctx, "batch_chunk_lease", None)
                lease = lease_factory() if callable(lease_factory) else nullcontext()
                with lease:
                    futures = [
                        pool.submit(_process_stft_batch, batch, *args_common)
                        for batch in batches[offset:offset + workers]
                    ]
                    completed = [future.result() for future in futures]
                yield from completed
    else:
        for batch in batches:
            if check_cancelled is not None:
                check_cancelled()
            lease_factory = getattr(exec_ctx, "batch_chunk_lease", None)
            lease = lease_factory() if callable(lease_factory) else nullcontext()
            with lease:
                result = _process_stft_batch(batch, *args_common)
            yield result
