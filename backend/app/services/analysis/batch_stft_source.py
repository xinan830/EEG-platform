"""Bounded recording access for batched spectrogram requests."""

from __future__ import annotations

import inspect
from typing import Any

import numpy as np

from app.algorithm_runtime.batch_inputs import SpectrogramBlock, SpectrogramRead
from app.scientific.contracts.preprocessing import (
    ArtifactRejectionSpec,
    ArtifactRemovalSpec,
    BadChannelSpec,
    OfflinePreprocessingSpec,
    ScientificFilterSpec,
)
from .analysis_input_validation import validate_recording_analysis_input

_READ_CHUNK_SAMPLES = 1_000_000


def supports_spectrogram_batch(ctx: Any) -> bool:
    if "load_spectrogram" in getattr(ctx, "__dict__", {}):
        return False
    if "load_spectrogram" in getattr(getattr(ctx, "_spectral_analysis", None), "__dict__", {}):
        return False
    art_rej = getattr(ctx, "_artifact_rejection_spec", None)
    art_rem = getattr(ctx, "_artifact_removal_spec", None)
    if art_rej is not None and art_rej.normalized().is_active:
        return False
    if art_rem is not None and art_rem.normalized().is_active:
        return False
    return True


def read_spectrogram_batch(ctx: Any, request: SpectrogramRead) -> SpectrogramBlock:
    recordings = ctx._recordings
    recording = ctx._recording
    check_cancelled = request.check_cancelled
    context_s, notch_hz = request.context_s, request.notch_hz
    low_hz, high_hz = request.low_hz, request.high_hz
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
        min_start_s = request.start_s
        max_end_s = request.end_s
        validate_recording_analysis_input(
            sample_count / sfreq, sfreq, session.channel_names,
            float(min_start_s), float(max_end_s), [request.channel],
            frequency_range=(low_hz, max(high_hz, request.output_high_hz)),
        )
        min_read = max(0, request.start_sample - context_samples)
        max_read = min(sample_count, request.end_sample + context_samples)
        raw_1d = np.empty(max_read - min_read, dtype=np.float64)
        pos = min_read
        while pos < max_read:
            if check_cancelled is not None:
                check_cancelled()
            end_pos = min(max_read, pos + _READ_CHUNK_SAMPLES)
            block = session.read_samples(pos, end_pos, (request.channel,), check_cancelled=check_cancelled)
            if block.values_v.shape != (end_pos - pos, 1):
                raise ValueError("STFT 录音读取返回的样本数或列数不匹配")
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
    return SpectrogramBlock(
        raw_1d, min_read, context_samples, sample_count, sfreq, montage_id, montage_fingerprint,
        unavailable_intervals, resolved_spec.to_evidence(), resolved_spec.filter_spec.notch_q,
    )
