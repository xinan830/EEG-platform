"""Service orchestrating windowed EEG functional connectivity on preprocessed recordings."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.core.recording_time import analysis_samples
from app.services.analysis.cortical_inputs import select_cortical_channels
from app.models.connectivity import (
    ConnectivityEdge,
    ConnectivityHub,
    ConnectivityWindowRequest,
    ConnectivityWindowResponse,
)
from app.scientific.primitives import (
    BAND_RANGES_HZ,
    CONNECTIVITY_ALGORITHM_VERSION,
    MIN_CLEAN_EPOCHS,
    ConnectivityUnavailableError,
    compute_functional_connectivity,
)
from app.scientific.contracts.preprocessing import (
    ArtifactRejectionSpec,
    ArtifactRemovalSpec,
    BadChannelSpec,
)
from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.services.analysis.montage_formula_validation import is_single_electrode_formula as _is_single_electrode_formula
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recording_channel_roles import resolve_recording_roles, scientific_channel_names
from app.services.recordings.recordings import RecordingService


class ConnectivityService:
    """Computes real windowed functional connectivity matrices sharing offline preprocessing cache."""

    def __init__(
        self,
        recordings: RecordingService,
        offline_preprocessing: OfflineScientificPreprocessingService,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing

    def compute_window(
        self,
        recording_id: str,
        request: ConnectivityWindowRequest,
        *, execution_context: Any = None,
        request_id: str | None = None,
    ) -> ConnectivityWindowResponse:
        check = execution_context.check_cancelled if execution_context is not None else lambda: None
        check()
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        from .network_preparation import network_provenance, network_spec, validate_connectivity_band
        prep_spec = network_spec(request)
        bad_spec, art_spec, rem_spec = prep_spec.bad_channels, prep_spec.artifact_rejection, prep_spec.artifact_removal
        validate_connectivity_band(request)
        provenance_info = network_provenance(self._recordings, target_recording)
        prepared = self._offline_preprocessing.prepare_continuous(
            target_recording,
            low_hz=request.low_hz,
            high_hz=request.high_hz,
            notch_hz=request.notch_hz,
            preprocessing_spec=prep_spec, execution_context=execution_context,
        )

        check()
        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample, end_sample = analysis_samples(
            request.start_s, sfreq, total_samples, window_s=request.window_s,
        )
        if start_sample >= total_samples or end_sample <= start_sample:
            raise ConnectivityUnavailableError(
                "WINDOW_OUT_OF_RANGE",
                "请求的连接分析时间窗超出记录有效范围。",
            )

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        storage_dir = getattr(self._recordings, "storage_dir", None)
        roles = resolve_recording_roles(storage_dir, target_recording) if (storage_dir is not None and hasattr(target_recording, "extension")) else ()
        selection = select_cortical_channels(
            prepared.channel_names, scientific, provenance_info,
            (r.name for r in roles if not r.identity.is_eeg_primary),
            require_single=True, check_cancelled=check,
        )
        cortical_indices, cortical_channels = selection.indices, selection.channels
        excluded_non_cortical = selection.excluded

        if len(cortical_channels) < 2:
            raise ConnectivityUnavailableError(
                "INSUFFICIENT_CORTICAL_CHANNELS",
                "去除非皮层参考导联后不足 2 个有效通道，无法计算功能连接。",
            )

        window_v = np.ascontiguousarray(prepared.data[start_sample:end_sample, cortical_indices], dtype=np.float64)
        artifact_limit_uv = None
        if art_spec is not None and art_spec.policy == "reject":
            low_hz, _ = BAND_RANGES_HZ[request.band]
            epoch_samples = int(np.ceil(max(2.0, 5.0 / low_hz) * sfreq))
            analyzed_samples = ((end_sample - start_sample) // epoch_samples) * epoch_samples
            analyzed_end_sample = start_sample + analyzed_samples
            selected_channels = {channel.casefold() for channel in cortical_channels}
            for segment in getattr(prepared, "artifact_intervals", ()) or ():
                segment_channels = {str(channel).casefold() for channel in (getattr(segment, "channels", ()) or ())}
                if segment_channels and not (segment_channels & selected_channels):
                    continue
                if int(segment.start_sample) < analyzed_end_sample and int(segment.end_sample) > start_sample:
                    raise ConnectivityUnavailableError(
                        "REJECTED_ARTIFACT_INTERVAL",
                        "请求的功能连接时间窗与已拒收伪迹区间相交。",
                    )
        check()
        result = compute_functional_connectivity(
            window_v,
            sfreq,
            cortical_channels,
            metric=request.metric,
            band=request.band,
            artifact_peak_uv=artifact_limit_uv,
        )

        coverage_end = start_sample + result.epoch_count * round(result.epoch_s * sfreq)
        effective_bad = bad_spec.normalized() if bad_spec is not None else BadChannelSpec()
        effective_artifact = art_spec.normalized() if art_spec is not None else ArtifactRejectionSpec()
        effective_removal = rem_spec.normalized() if rem_spec is not None else ArtifactRemovalSpec()
        effective_ev = build_effective_evidence_v1(
            analysis_request=request,
            recording_id=recording_id,
            source_sha256=target_recording.source_sha256,
            algorithm_id="connectivity",
            algorithm_version=CONNECTIVITY_ALGORITHM_VERSION,
            requested_start_s=float(request.start_s),
            requested_end_s=float(request.start_s + request.window_s),
            effective_start_s=float(start_sample / sfreq),
            effective_end_s=coverage_end / sfreq,
            original_sfreq_hz=sfreq,
            effective_sfreq_hz=sfreq,
            effective_channels=list(result.channels),
            excluded_channels=excluded_non_cortical,
            selected_reference=str(provenance_info.get("analysis_reference") or ""),
            effective_reference=str(provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=str(getattr(prepared, "source_identity", "") or ""),
            band_id=str(request.band),
            low_hz=float(result.band_range_hz[0]),
            high_hz=float(result.band_range_hz[1]),
            unit=str(request.metric),
            quality_status="valid" if result.clean_epoch_count >= MIN_CLEAN_EPOCHS else "invalid",
            sample_start=start_sample,
            sample_end=coverage_end,
            effective_clean_duration_s=result.clean_epoch_count * result.epoch_s,
            request_id=request_id,
        )
        execution_snapshot = build_execution_snapshot(
            effective_evidence=effective_ev,
            algorithm_label="功能连接",
            signal_processing=extract_signal_processing(
                preprocessing={
                    "bad_channels": effective_bad.to_evidence(),
                    "artifact_rejection": effective_artifact.to_evidence(),
                    "artifact_removal": effective_removal.to_evidence(),
                },
                filter_low_hz=float(request.low_hz),
                filter_high_hz=float(request.high_hz),
                notch_hz=None if request.notch_hz is None else float(request.notch_hz),
                filter_phase="zero_phase",
                preprocessing_identity=str(effective_ev.get("preprocessing_identity") or ""),
            ),
            algorithm_params=[
                SnapshotParamItem("metric", "连接方法", str(result.metric_label)),
                SnapshotParamItem("band", "目标频段", f"{result.band_label} ({result.band_range_hz[0]:g}–{result.band_range_hz[1]:g} Hz)"),
                SnapshotParamItem("pairs", "通道对数", f"{len(result.edges)}"),
                SnapshotParamItem("epochs", "有效分段", f"{result.clean_epoch_count}/{result.epoch_count} ({result.epoch_s:g} s/段)"),
            ],
            input_unit=str(result.metric),
            scope_kind="window",
            selected_montage_id=request.montage_id,
        )
        return ConnectivityWindowResponse(
            recording_id=recording_id,
            metric=result.metric,
            metric_label=result.metric_label,
            band=result.band,
            band_label=result.band_label,
            band_range_hz=[result.band_range_hz[0], result.band_range_hz[1]],
            requested_start_s=float(request.start_s),
            requested_window_s=float(request.window_s),
            actual_start_s=float(start_sample / sfreq),
            actual_end_s=coverage_end / sfreq,
            sfreq_hz=sfreq,
            channels=list(result.channels),
            excluded_non_cortical_channels=excluded_non_cortical,
            excluded_unusable_channels=list(result.excluded_unusable_channels),
            matrix=[[float(v) for v in row] for row in result.matrix],
            edges=[ConnectivityEdge(**edge) for edge in result.edges],
            hubs=[ConnectivityHub(**hub) for hub in result.hubs],
            mean_strength=result.mean_strength,
            max_strength=result.max_strength,
            epoch_count=result.epoch_count,
            clean_epoch_count=result.clean_epoch_count,
            epoch_s=result.epoch_s,
            algorithm_version=CONNECTIVITY_ALGORITHM_VERSION,
            provenance={
                "filter_hz": [float(request.low_hz), float(request.high_hz)],
                "notch_hz": None if request.notch_hz is None else float(request.notch_hz),
                "filter_phase": "zero_phase",
                "filter_scope": "contiguous_clean_segments",
                "edge_transform": "clip_band_mean_to_unit_interval",
                "unclipped_wpli_matrix": result.unclipped_wpli_matrix,
                "montage_id": request.montage_id,
                "preprocessing": {
                    "bad_channels": effective_bad.to_evidence(),
                    "artifact_rejection": effective_artifact.to_evidence(),
                    "artifact_removal": effective_removal.to_evidence(),
                },
                "quality_control": {
                    "minimum_clean_epochs": MIN_CLEAN_EPOCHS,
                    "finite_epoch_required": True,
                    "primitive_peak_amplitude_limit_uv": artifact_limit_uv,
                    "artifact_policy": effective_artifact.policy,
                    "artifact_rejection_enabled": effective_artifact.policy == "reject",
                    "frequency_reduction": "arithmetic_mean_of_frequency_bin_estimates",
                },
                "source_sha256": target_recording.source_sha256,
                "analysis_reference": provenance_info.get("analysis_reference"),
                "channel_formula_status": "validated" if provenance_info.get("formulas") else "unavailable",
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
                "execution_snapshot": execution_snapshot,
            },
        )
