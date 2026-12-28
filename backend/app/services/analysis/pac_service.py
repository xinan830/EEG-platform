"""Service orchestration, cortical channel gating, and bounded caching for Tort MI PAC."""

from __future__ import annotations

from app.core.recording_time import analysis_samples
from app.services.analysis.window_rejections import WindowRejections
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
import hashlib
from contextlib import nullcontext

from app.core.provenance import execution_environment, implementation_version
from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.services.analysis.pac_execution import PacExecutionControl
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
import json
from typing import Any

import numpy as np

from app.models.pac import PacAnalyzeRequest, PacAnalyzeResponse, PacChannelResultDto
from app.services.analysis.cortical_inputs import select_cortical_channels
from app.scientific.primitives import PAC_ALGORITHM_VERSION, compute_pac_comodulogram
from app.services.recordings.recording_channel_roles import scientific_channel_names
from app.services.analysis.cortical_inputs import (
    analysis_montage, require_cortical_names, input_identity, attach_request_id,
)

IMPLEMENTATION_IDENTITY = implementation_version()

class PacUnavailableError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PacService:
    """Computes static Tort MI comodulograms with segment-preserving surrogates and BH-FDR."""

    def __init__(self, recordings: Any, offline_preprocessing: Any, *, max_cache_entries: int = 24,
                 compute_coordinator: ScientificComputeCoordinator | None = None) -> None:
        self._coordinator = compute_coordinator
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._cache = GenerationBoundedResponseCache[PacAnalyzeResponse](max_cache_entries)

    def clear_caches(self) -> None:
        self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        return self._cache.invalidate_recording(recording_id)

    @staticmethod
    def _build_cache_key(
        recording_id: str, source_identity: str, roles_sig: str, request: PacAnalyzeRequest,
    ) -> str:
        payload = json.dumps(
            {
                "algo": PAC_ALGORITHM_VERSION,
                "impl": IMPLEMENTATION_IDENTITY,
                "rec": recording_id,
                "src": source_identity,
                "roles": roles_sig,
                "req": request.model_dump(mode="json"),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def analyze(
        self, recording_id: str, request: PacAnalyzeRequest, *, request_id: str | None = None,
        execution_control: PacExecutionControl | None = None,
    ) -> PacAnalyzeResponse:
        """Admit bounded interactive computation and propagate cancellation to every stage."""
        control = execution_control or PacExecutionControl(request_id)
        generation = self._cache.snapshot_generation()
        lease = (self._coordinator.acquire("interactive", control.check_cancelled)
                 if self._coordinator is not None else nullcontext())
        with lease:
            control.check_cancelled()
            return self._analyze(recording_id, request, request_id, control, generation)

    def _analyze(self, recording_id: str, request: PacAnalyzeRequest, request_id: str | None,
                 control: PacExecutionControl, generation: int) -> PacAnalyzeResponse:
        target_recording = analysis_montage(self._recordings, recording_id, request.montage_id)
        scientific = require_cortical_names(
            scientific_channel_names(self._recordings, target_recording), PacUnavailableError)

        bad_spec, art_spec, rem_spec = (
            request.preprocessing.to_specs() if request.preprocessing is not None else (None, None, None)
        )
        filters = ScientificFilterSpec(request.low_hz, request.high_hz, request.notch_hz,
                                       scope="contiguous_clean_segments")
        spec = OfflinePreprocessingSpec(filters, bad_spec, art_spec, rem_spec)
        prepared = self._offline_preprocessing.prepare_continuous(
            target_recording,
            preprocessing_spec=spec, execution_context=control,
            low_hz=request.low_hz,
            high_hz=request.high_hz,
            notch_hz=request.notch_hz,
            bad_channel_spec=bad_spec if (bad_spec and bad_spec.is_active) else None,
            artifact_rejection_spec=art_spec if (art_spec and art_spec.is_active) else None,
            artifact_removal_spec=rem_spec if (rem_spec and rem_spec.is_active) else None,
        )

        control.check_cancelled()
        roles, roles_sig, source_id = input_identity(self._recordings, target_recording, prepared)
        cache_key = self._build_cache_key(
            recording_id, source_id, roles_sig, request,
        )
        control.check_cancelled()
        response = self._cache.get(cache_key, generation)
        control.check_cancelled()
        if generation != self._cache.snapshot_generation():
            raise PacUnavailableError("PAC_SOURCE_INVALIDATED", "计算期间输入已更新，请重新计算。")
        if response is not None:
            return attach_request_id(response, request_id)

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample, end_sample = analysis_samples(
            request.start_s, sfreq, total_samples, window_s=request.window_s,
        )
        if start_sample >= total_samples or end_sample <= start_sample:
            raise PacUnavailableError("WINDOW_OUT_OF_RANGE", "请求的 PAC 分析时间窗超出记录有效范围。")

        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        selection = select_cortical_channels(
            prepared.channel_names, scientific, provenance_info,
            (r.name for r in roles if not r.identity.is_eeg_primary),
            require_single=False, check_cancelled=control.check_cancelled,
        )
        cortical_indices, cortical_channels = selection.indices, selection.channels
        excluded_non_cortical = selection.excluded

        if not cortical_channels:
            raise PacUnavailableError("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")

        if request.channels:
            req_map = {c.casefold(): i for i, c in enumerate(cortical_channels)}
            selected_indices: list[int] = []
            selected_channels: list[str] = []
            for req_ch in request.channels:
                pos = req_map.get(req_ch.strip().casefold())
                if pos is not None and cortical_channels[pos] not in selected_channels:
                    selected_indices.append(cortical_indices[pos])
                    selected_channels.append(cortical_channels[pos])
            if len(selected_channels) != len(request.channels):
                raise PacUnavailableError("REQUESTED_CHANNELS_UNAVAILABLE", "请求的通道不在已确认的皮层 EEG 集合中。")
        else:
            selected_indices = cortical_indices[:1] if request.channel_scope == "selected" else cortical_indices
            selected_channels = cortical_channels[:1] if request.channel_scope == "selected" else cortical_channels

        reject_active = art_spec is not None and art_spec.policy == "reject"
        rejected = WindowRejections.resolve(
            (getattr(prepared, "artifact_intervals", ()) or ()) if reject_active else (),
            selected_channels, start_sample, end_sample,
        )

        window_values_v = np.asarray(prepared.data[start_sample:end_sample, selected_indices], dtype=np.float64)
        res = compute_pac_comodulogram(
            window_values_v,
            sfreq,
            selected_channels,
            bad_intervals_samples=rejected.shared,
            channel_bad_intervals_samples=rejected.by_channel,
            phase_freqs_hz=request.phase_freqs_hz,
            amp_freqs_hz=request.amp_freqs_hz,
            phase_bandwidth_hz=request.phase_bandwidth_hz,
            amp_bandwidth_hz=request.amp_bandwidth_hz,
            filter_order=request.filter_order,
            n_bins=request.n_bins,
            n_surrogates=request.n_surrogates,
            random_seed=request.random_seed,
            fdr_alpha=request.fdr_alpha,
            preprocessing_band_hz=(request.low_hz, request.high_hz),
            preprocessing_notch_hz=request.notch_hz,
            preprocessing_notch_q=filters.notch_q,
            check_cancelled=control.check_cancelled,
        )

        warnings: list[str] = []
        if not any(spec is not None and spec.is_active for spec in (bad_spec, art_spec, rem_spec)):
            warnings.append("当前未启用坏导/坏段/ICA 清洗，伪迹可能产生虚假相位—幅值耦合。")
        if request.n_surrogates == 0:
            warnings.append("当前未运行循环移位 surrogate 检验（仅展示原始 MI 效应量，未做显著性校正）。")

        if any(c.tested_cell_count < c.valid_cell_count for c in res.channels) and request.n_surrogates:
            warnings.append("部分 MI 有效但片段不足以运行 surrogate；请查看逐格推断状态，不能将其视为不显著。")
        if any(reason in {"PREPROCESSING_BAND_UNSUPPORTED", "PREPROCESSING_NOTCH_INTERSECTION"}
               for c in res.channels for row in c.unavailable_reason_matrix for reason in row):
            warnings.append("部分频率格与已应用的带通/陷波不相容，已标记不可用；未自动更改预处理。")
        channel_dtos = [
            PacChannelResultDto(
                channel=c.channel,
                mi_matrix=c.mi_matrix,
                p_value_matrix=c.p_value_matrix,
                q_value_matrix=c.q_value_matrix,
                significant_matrix=c.significant_matrix,
                unavailable_reason_matrix=c.unavailable_reason_matrix,
                inference_status_matrix=c.inference_status_matrix,
                tested_cell_count=c.tested_cell_count,
                peak_phase_freq_hz=c.peak_phase_freq_hz,
                peak_amp_freq_hz=c.peak_amp_freq_hz,
                peak_mi=c.peak_mi,
                peak_p_value=c.peak_p_value,
                peak_q_value=c.peak_q_value,
                peak_significant=c.peak_significant,
                peak_phase_histogram=c.peak_phase_histogram,
                valid_cell_count=c.valid_cell_count,
                total_cell_count=c.total_cell_count,
            )
            for c in res.channels
        ]

        sig_count = sum(sum(1 for row in c.significant_matrix for s in row if s) for c in res.channels)
        clean_count = rejected.common_clean_samples(window_values_v[:end_sample - start_sample])
        effective_ev = build_effective_evidence_v1(
            effective_clean_duration_s=clean_count / sfreq,
            extra={"clean_duration_basis": "common_finite_unrejected_input"},
            analysis_request=request,
            recording_id=recording_id, source_sha256=getattr(target_recording, "source_sha256", None),
            algorithm_id="pac", algorithm_version=res.algorithm_version,
            requested_start_s=float(request.start_s), requested_end_s=float(request.start_s + request.window_s),
            effective_start_s=start_sample / sfreq, effective_end_s=end_sample / sfreq,
            original_sfreq_hz=sfreq, effective_sfreq_hz=sfreq,
            effective_channels=selected_channels, excluded_channels=excluded_non_cortical,
            selected_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            effective_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=str(getattr(getattr(prepared, "contract", None), "identity", None) or getattr(prepared, "source_identity", "") or ""),
            band_id="pac_comodulogram", low_hz=float(request.low_hz), high_hz=float(request.high_hz),
            unit="tort_mi", quality_status="valid", sample_start=start_sample, sample_end=end_sample,
            request_id=request_id,
        )
        p_freqs = list(res.phase_freqs_hz)
        a_freqs = list(res.amp_freqs_hz)
        execution_snapshot = build_execution_snapshot(
            effective_evidence=effective_ev,
            algorithm_label="PAC 相位耦合",
            signal_processing=extract_signal_processing(
                preprocessing=request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
                filter_low_hz=float(request.low_hz),
                filter_high_hz=float(request.high_hz),
                notch_hz=None if request.notch_hz is None else float(request.notch_hz),
                filter_phase="zero_phase",
                preprocessing_identity=str(getattr(getattr(prepared, "contract", None), "identity", None) or getattr(prepared, "source_identity", "") or ""),
            ),
            algorithm_params=[
                SnapshotParamItem("phase_band", "相位频段", f"{p_freqs[0]:g}–{p_freqs[-1]:g} Hz ({len(p_freqs)} 点)" if p_freqs else "—"),
                SnapshotParamItem("amp_band", "振幅频段", f"{a_freqs[0]:g}–{a_freqs[-1]:g} Hz ({len(a_freqs)} 点)" if a_freqs else "—"),
                SnapshotParamItem("n_surrogates", "置换次数", str(res.n_surrogates)),
                SnapshotParamItem("sig_cells", "显著单元数", str(sig_count)),
            ],
            input_unit="tort_mi",
            scope_kind="window",
            selected_montage_id=request.montage_id,
            warnings=warnings,
        )
        response = PacAnalyzeResponse(
            recording_id=recording_id,
            algorithm_version=res.algorithm_version,
            implementation_version=IMPLEMENTATION_IDENTITY,
            start_s=start_sample / sfreq,
            end_s=end_sample / sfreq,
            sampling_rate_hz=sfreq,
            phase_freqs_hz=list(res.phase_freqs_hz),
            amp_freqs_hz=list(res.amp_freqs_hz),
            n_bins=res.n_bins,
            n_surrogates=res.n_surrogates,
            random_seed=res.random_seed,
            fdr_alpha=res.fdr_alpha,
            family_size=res.family_size,
            channel_names=selected_channels,
            available_cortical_channels=cortical_channels,
            excluded_non_cortical_channels=excluded_non_cortical,
            channels=channel_dtos,
            warnings=warnings,
            provenance={
                "recording_id": recording_id,
                "source_sha256": getattr(target_recording, "source_sha256", None),
                "source": provenance_info,
                "source_identity": str(getattr(prepared, "source_identity", "")),
                "prepared_identity": str(getattr(getattr(prepared, "contract", None), "identity", "")),
                "config_sha256": hashlib.sha256(request.model_dump_json().encode()).hexdigest(),
                "request_parameters": request.model_dump(mode="json"),
                "environment": execution_environment(),
                "start_sample": start_sample,
                "end_sample": end_sample,
                "preprocessing_scope": filters.scope,
                "preprocessing_spec": spec.to_evidence(),
                "artifact_removal_evidence": getattr(prepared, "artifact_removal_evidence", None),
                "filter_support_policy": "full_band_inside_passband_and_outside_notch_half_power_band",
                "filter_order": request.filter_order,
                "edge_trim_cycles": 2.0,
                "min_cycles_per_segment": 3.0,
                "min_total_cycles": 20.0,
                "cell_rng_policy": "sha256(seed,casefold_channel,phase_frequency,amplitude_frequency)-v1",
                "request_id": request_id,
                "start_s": start_sample / sfreq,
                "end_s": end_sample / sfreq,
                "channel_order": selected_channels,
                "excluded_non_cortical_channels": excluded_non_cortical,
                "effective_reference": provenance_info.get("montage_name") or provenance_info.get("analysis_reference"),
                "montage_id": request.montage_id,
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
                "execution_snapshot": execution_snapshot,
                "filter": {"low_hz": request.low_hz, "high_hz": request.high_hz, "notch_hz": request.notch_hz},
                "preprocessing": request.preprocessing.model_dump(mode="json"),
                "algorithm_version": res.algorithm_version,
                "implementation_version": IMPLEMENTATION_IDENTITY,
                "phase_bandwidth_hz": res.phase_bandwidth_hz,
                "amp_bandwidth_mode": "adaptive_max(4,2*fp)" if res.amp_bandwidth_hz is None else f"fixed_{res.amp_bandwidth_hz}",
                "n_bins": res.n_bins,
                "n_surrogates": res.n_surrogates,
                "random_seed": res.random_seed,
                "min_shift_rule": "max(1/f_p, 0.5s)",
                "multiple_comparison_family": "all_testable_cells_in_requested_channels",
                "family_size": res.family_size,
                "fdr_method": "benjamini_hochberg",
                "fdr_alpha": res.fdr_alpha,
                "significant_cell_count": sig_count,
            },
        )
        self._cache.publish_response(cache_key, recording_id, generation, response, control)
        if generation != self._cache.snapshot_generation():
            raise PacUnavailableError("PAC_SOURCE_INVALIDATED", "计算期间输入已更新，请重新计算。")
        return response
