"""Owned temporary maps for unchanged continuous offline preprocessing."""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np

from app.scientific.primitives import preprocess_blocks
from app.algorithm_runtime.execution_control import ExecutionControl
from app.services.preprocessing.analysis_preprocess_cache import PreprocessedRecording
from app.services.preprocessing.mapped_arrays import MappedArrays
from app.scientific.electrodes.analysis_roles import VirtualOz


def mapped_preprocess(recordings: Any, recording: Any, *, low_hz: float,
                      high_hz: float, notch_hz: float | None, notch_q: float = 30.0,
                      channels: list[str] | None = None, execution_context: ExecutionControl | None = None,
                      bad_channel_spec: Any = None, artifact_rejection_spec: Any = None,
                      artifact_removal_spec: Any = None,
                      annotated_source: PreprocessedRecording | None = None,
                      artifact_reference_channels=(), virtual_oz: VirtualOz | None = None,
                      raw_unprojected: bool = False,
                      filter_scope: str = "whole_recording_before_window_slice") -> PreprocessedRecording:
    policy = getattr(execution_context, "preparation_resource_policy", None)
    owner = MappedArrays() if policy is None else MappedArrays(policy)
    session = None
    def check_cancelled():
        if execution_context is not None:
            execution_context.check_cancelled()
    try:
        options = {}
        if artifact_reference_channels:
            options["artifact_reference_channels"] = artifact_reference_channels
        if raw_unprojected:
            options["raw_unprojected"] = True
        if bad_channel_spec is not None:
            options["bad_channel_spec"] = bad_channel_spec
        session = recordings.open_access_session(recording, **options)
        if virtual_oz is not None:
            from app.services.recordings.virtual_oz_reader import with_virtual_oz
            session = with_virtual_oz(session, virtual_oz)
        lookup = {name.casefold(): name for name in session.channel_names}
        names = tuple(session.channel_names) if channels is None else tuple(lookup[name.casefold()] for name in channels)
        if not raw_unprojected and virtual_oz is not None and channels is None:
            # A custom access session may still expose unconfirmed physical inputs.
            from app.services.recordings.recording_channel_roles import scientific_channel_names
            eligible = {name.casefold() for name in scientific_channel_names(recordings, recording)}
            eligible.add(virtual_oz.name.casefold())
            names = tuple(name for name in names if name.casefold() in eligible)
        shape = (session.sample_count, len(names))
        target = owner.allocate(shape)
        block_samples = max(1, min(65536, (8 * 1024**2) // (8 * len(names))))
        source = None
        report = None
        raw_valid_rows_sha256: str | None = None
        if annotated_source is not None:
            if (annotated_source.channel_names != names or annotated_source.data.shape != shape
                    or annotated_source.sfreq != session.sampling_rate_hz
                    or annotated_source.source_identity != session.identity
                    or annotated_source.artifact_report is None):
                raise ValueError('ARTIFACT_REPORT_SOURCE_MISMATCH: 坏段报告与当前输入不一致')
            raw_valid_rows_sha256 = annotated_source.raw_valid_rows_sha256
            raw_mask_hasher = hashlib.sha256() if raw_valid_rows_sha256 is None else None
            for start in range(0, session.sample_count, block_samples):
                check_cancelled()
                stop = min(start + block_samples, session.sample_count)
                target[start:stop] = annotated_source.data[start:stop]
                if raw_mask_hasher is not None:
                    raw_mask_hasher.update(np.all(np.isfinite(target[start:stop]), axis=1).astype(np.bool_, copy=False).tobytes())
            if raw_mask_hasher is not None:
                raw_valid_rows_sha256 = raw_mask_hasher.hexdigest()
        else:
            source = owner.allocate(shape)
            raw_mask_hasher = hashlib.sha256()
            for start in range(0, session.sample_count, block_samples):
                check_cancelled()
                stop = min(start + block_samples, session.sample_count)
                source[start:stop] = session.read_samples(
                    start, stop, names, check_cancelled=check_cancelled,
                ).values_v
                raw_mask_hasher.update(np.all(np.isfinite(source[start:stop]), axis=1).astype(np.bool_, copy=False).tobytes())
            raw_valid_rows_sha256 = raw_mask_hasher.hexdigest()
            if filter_scope == "contiguous_clean_segments":
                from app.services.preprocessing.clean_segment_preparation import prepare_clean_segments
                report = prepare_clean_segments(source, target, session.sampling_rate_hz, names,
                    artifact_rejection_spec, low_hz=low_hz, high_hz=high_hz, notch_hz=notch_hz,
                    notch_q=notch_q, check_cancelled=check_cancelled,
                    allocate=owner.allocate, release=owner.release,
                    valid_channel_names=(*session.channel_names, *getattr(recording, "channels", ())))
            else:
                preprocess_blocks(source, target, session.sampling_rate_hz, owner.allocate,
                                  low_hz=low_hz, high_hz=high_hz, notch_hz=notch_hz,
                                  notch_q=notch_q, check_cancelled=check_cancelled, release=owner.release,
                                  block_samples=block_samples)
        report = annotated_source.artifact_report if annotated_source is not None else report
        artifact_intervals: tuple[Any, ...] = report.segments if report is not None else ()
        if filter_scope != "contiguous_clean_segments" and artifact_rejection_spec is not None and artifact_rejection_spec.normalized().is_active:
            from app.scientific.artifact_segments import apply_artifact_rejection_mask, detect_artifact_segments

            check_cancelled()
            norm_art = artifact_rejection_spec.normalized()
            # Use wideband detrended signal for PTP if the analysis low-pass is narrow (<45 Hz),
            # and broadband source for muscle z-score so 110-140 Hz EMG is never attenuated.
            ptp_source = target
            wide_hi = min(45.0, (session.sampling_rate_hz / 2.0) - 1.5)
            if report is None and norm_art.peak_to_peak_uv is not None and high_hz < 45.0 and wide_hi > max(high_hz, 1.0):
                from app.scientific.primitives import detrend_and_filter_for_inspection

                ptp_source, _ = detrend_and_filter_for_inspection(
                    source, session.sampling_rate_hz,
                    low_hz=min(low_hz, 0.5), high_hz=wide_hi, notch_hz=notch_hz, notch_q=notch_q,
                )
            report = report or detect_artifact_segments(
                ptp_source, session.sampling_rate_hz, names, norm_art,
                muscle_values_v=source, valid_channel_names=(*session.channel_names, *getattr(recording, "channels", ())),
            )
            artifact_intervals = report.segments
            if norm_art.policy == "reject" and artifact_intervals:
                apply_artifact_rejection_mask(target, artifact_intervals, names, in_place=True)
        norm_rem = artifact_removal_spec.normalized() if artifact_removal_spec is not None else None
        keep_source_for_ica = source is not None and norm_rem is not None and norm_rem.method == "ica_infomax"
        if source is not None and not keep_source_for_ica:
            owner.release(source)
            source = None
        artifact_removal_evidence: dict[str, object] | None = None
        if norm_rem is not None and norm_rem.is_active:
            from app.services.preprocessing.artifact_removal_preparation import apply_prepared_removal
            from app.scientific.contracts.preprocessing import ScientificFilterSpec
            check_cancelled()
            try:
                target[:], artifact_removal_evidence = apply_prepared_removal(
                    recordings, recording, session, target, names, norm_rem,
                    filters=ScientificFilterSpec(low_hz, high_hz, notch_hz, notch_q, scope=filter_scope),
                    bad_spec=bad_channel_spec, artifact_spec=artifact_rejection_spec,
                    owner=owner, check_cancelled=check_cancelled, raw_source=source,
                    fit_validity_mask_sha256=raw_valid_rows_sha256)
            finally:
                if source is not None:
                    owner.release(source)
                    source = None
        session._validate_source()
        return PreprocessedRecording(
            target, session.sampling_rate_hz, names, owner,
            artifact_intervals=artifact_intervals,
            artifact_removal_evidence=artifact_removal_evidence,
            artifact_report=report,
            source_identity=session.identity,
            raw_valid_rows_sha256=raw_valid_rows_sha256,
        )
    except BaseException:
        owner.close()
        raise
    finally:
        if session is not None:
            session.close()
