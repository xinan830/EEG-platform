"""Orchestration for quality-aware YASA spindle and slow-wave detection."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.models.sleep_microstructure import (
    SleepMicrostructureEvent,
    SleepMicrostructureRequest,
    SleepMicrostructureResponse,
    SleepMicrostructureStageSummary,
)
from app.models.sleep_staging import SleepStagingResponse
from app.scientific.artifact_segments import detect_artifact_segments
from app.scientific.primitives import (
    build_sleep_event_mask,
    complete_sleep_epoch_extent,
    detect_valid_runs,
)
from app.scientific.primitives import SleepStagingUnavailableError
from app.services.recordings.recording_channel_roles import role_fingerprint
from app.services.recordings.recordings import RecordingService


class SleepMicrostructureService:
    def __init__(self, recordings: RecordingService, sleep_staging) -> None:
        self._recordings = recordings
        self._sleep_staging = sleep_staging

    def compute(self, recording_id: str, request: SleepMicrostructureRequest) -> SleepMicrostructureResponse:
        staging: SleepStagingResponse = self._sleep_staging.compute_sleep_staging(
            recording_id, request.staging
        )
        if staging.staging_digest != request.staging_digest:
            raise SleepStagingUnavailableError(
                "SLEEP_MICROSTRUCTURE_STAGING_EXPIRED",
                "睡眠分期结果已变化，请先刷新睡眠分期后再检测。",
            )
        recording = self._recordings.require_recording(recording_id)
        target = recording if not request.staging.montage_id else self._recordings.select_analysis_montage(
            recording, request.staging.montage_id
        )
        expected_role_fp = staging.provenance.role_fingerprint
        if expected_role_fp and role_fingerprint(self._recordings.storage_dir, target) != expected_role_fp:
            raise SleepStagingUnavailableError(
                "SLEEP_MICROSTRUCTURE_STAGING_EXPIRED",
                "通道身份已变化，请重新执行睡眠分期。",
            )
        effective_montage = request.staging.montage_id or target.selected_montage_id
        with self._recordings.open_access_session(
            target, analysis_montage_id=effective_montage
        ) as session:
            if (
                session.identity.source_sha256 != staging.provenance.source_sha256
                or session.identity.signal_view_sha256 != staging.provenance.signal_view_sha256
            ):
                raise SleepStagingUnavailableError("SLEEP_MICROSTRUCTURE_STAGING_EXPIRED", "原始文件身份已变化。")
            rate = float(session.sampling_rate_hz)
            epoch_count, scored_samples, trailing = complete_sleep_epoch_extent(session.sample_count, rate)
            if epoch_count != staging.provenance.epoch_count:
                raise SleepStagingUnavailableError("SLEEP_MICROSTRUCTURE_STAGING_EXPIRED", "采样网格已变化。")
            block = session.read_samples(0, scored_samples, channels=[staging.provenance.eeg_channel])
            if block.unavailable_intervals:
                raise SleepStagingUnavailableError(
                    "SLEEP_MICROSTRUCTURE_SOURCE_GAPS", "主 EEG 有不可用区间，无法进行微结构检测。"
                )
            signal = block.values_v[:, 0]
            rows = staging.epochs
            if staging.review:
                rows = rows[staging.review.first_epoch:staging.review.end_exclusive]
            epoch_rows = [(ep.start_s, ep.end_s, ep.stage) for ep in rows]
            rejected: list[tuple[int, int]] = []
            artifact_rejection = request.artifact_rejection
            if artifact_rejection is not None and artifact_rejection.policy == "reject":
                report = detect_artifact_segments(
                    block.values_v, rate, [staging.provenance.eeg_channel],
                    artifact_rejection.to_spec(),
                )
                rejected = [(seg.start_sample, seg.end_sample) for seg in report.segments]
            hypno = build_sleep_event_mask(scored_samples, rate, epoch_rows, rejected)
        engine_version, events, hypno = detect_valid_runs(
            signal, rate, staging.provenance.eeg_channel, hypno, rejected
        )
        summaries = _summaries(events, hypno, rate)
        return SleepMicrostructureResponse(
            staging_digest=staging.staging_digest,
            channel=staging.provenance.eeg_channel,
            sampling_rate_hz=rate,
            scored_duration_s=scored_samples / rate,
            isolated_rejections=bool(rejected),
            engine_version=engine_version,
            events=[
                SleepMicrostructureEvent(
                    kind=event.kind, stage=event.stage, channel=staging.provenance.eeg_channel,
                    start_s=event.start_s, peak_s=event.peak_s, end_s=event.end_s,
                    duration_s=event.duration_s, amplitude_uv=event.amplitude_uv,
                    frequency_hz=event.frequency_hz, negative_peak_uv=event.negative_peak_uv,
                    slope_uv_per_s=event.slope_uv_per_s,
                ) for event in events
            ],
            summaries=summaries,
        )


def _summaries(events, hypno: np.ndarray, rate: float) -> list[SleepMicrostructureStageSummary]:
    output = []
    for kind in ("spindle", "slow_wave"):
        for stage, code in (("N2", 2), ("N3", 3)):
            valid_minutes = float(np.count_nonzero(hypno == code) / rate / 60.0)
            selected = [event for event in events if event.kind == kind and event.stage == stage]
            output.append(SleepMicrostructureStageSummary(
                kind=kind, stage=stage, event_count=len(selected),
                valid_minutes=valid_minutes,
                density_per_min=(len(selected) / valid_minutes if valid_minutes > 0 else None),
                mean_duration_s=(float(np.mean([e.duration_s for e in selected])) if selected else None),
                mean_amplitude_uv=(float(np.mean([e.amplitude_uv for e in selected])) if selected else None),
            ))
    return output
