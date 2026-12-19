"""Service orchestrating windowed EEG functional connectivity on preprocessed recordings."""

from __future__ import annotations

import numpy as np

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
    NON_CORTICAL_CHANNEL_KEYS,
    ConnectivityUnavailableError,
    canonical_channel_key,
    compute_functional_connectivity,
)
from app.scientific.contracts.preprocessing import (
    ArtifactRejectionSpec,
    ArtifactRemovalSpec,
    BadChannelSpec,
)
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
    ) -> ConnectivityWindowResponse:
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        bad_spec, art_spec, rem_spec = (
            request.preprocessing.to_specs() if request.preprocessing is not None else (None, None, None)
        )
        from .network_preparation import network_spec, validate_connectivity_band
        validate_connectivity_band(request)
        prepared = self._offline_preprocessing.prepare_continuous(
            target_recording,
            low_hz=request.low_hz,
            high_hz=request.high_hz,
            notch_hz=request.notch_hz,
            preprocessing_spec=network_spec(request),
        )

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample = int(np.floor(request.start_s * sfreq))
        end_sample = min(total_samples, start_sample + int(round(request.window_s * sfreq)))
        if start_sample >= total_samples or end_sample <= start_sample:
            raise ConnectivityUnavailableError(
                "WINDOW_OUT_OF_RANGE",
                "请求的连接分析时间窗超出记录有效范围。",
            )

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        formulas = provenance_info.get("formulas") or []
        formula_by_name: dict[str, dict] = {}
        duplicate_formulas: set[str] = set()
        for formula in formulas:
            if not isinstance(formula, dict) or not formula.get("name"):
                continue
            key = str(formula["name"]).strip().casefold()
            if key in formula_by_name:
                duplicate_formulas.add(key)
            formula_by_name[key] = formula
        cortical_indices: list[int] = []
        cortical_channels: list[str] = []
        storage_dir = getattr(self._recordings, "storage_dir", None)
        roles = resolve_recording_roles(storage_dir, target_recording) if (storage_dir is not None and hasattr(target_recording, "extension")) else ()
        excluded_non_cortical: list[str] = [r.name for r in roles if not r.identity.is_eeg_primary]
        seen_excluded = {c.casefold() for c in excluded_non_cortical}
        for idx, ch_name in enumerate(prepared.channel_names):
            if ch_name.casefold() not in scientific:
                if ch_name.casefold() not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                continue
            if canonical_channel_key(ch_name) in NON_CORTICAL_CHANNEL_KEYS:
                if ch_name.casefold() not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                continue
            if formulas:
                formula = formula_by_name.get(ch_name.casefold())
                valid_formula = ch_name.casefold() not in duplicate_formulas and formula is not None and _is_single_electrode_formula(ch_name, formula)
                if not valid_formula:
                    excluded_non_cortical.append(ch_name)
                    continue
            cortical_indices.append(idx)
            cortical_channels.append(ch_name)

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
        result = compute_functional_connectivity(
            window_v,
            sfreq,
            cortical_channels,
            metric=request.metric,
            band=request.band,
            artifact_peak_uv=artifact_limit_uv,
        )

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
            effective_end_s=float(start_sample / sfreq + result.epoch_count * result.epoch_s),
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
            sample_end=end_sample,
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
            actual_end_s=float(start_sample / sfreq + result.epoch_count * result.epoch_s),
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
                "channel_formula_status": "validated" if formulas else "unavailable",
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
            },
        )
