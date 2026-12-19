"""Service orchestration, cortical channel gating, and bounded caching for Tort MI PAC."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
from contextlib import nullcontext

from app.core.provenance import execution_environment, implementation_version
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.services.analysis.pac_execution import PacExecutionControl
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
import json
from threading import RLock
from typing import Any

import numpy as np

from app.models.pac import PacAnalyzeRequest, PacAnalyzeResponse, PacChannelResultDto
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.scientific.primitives import PAC_ALGORITHM_VERSION, compute_pac_comodulogram
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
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
        self._generation = 0
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._max_cache_entries = max(4, int(max_cache_entries))
        self._cache_lock = RLock()
        self._cache: OrderedDict[str, tuple[str, PacAnalyzeResponse]] = OrderedDict()

    def clear_caches(self) -> None:
        with self._cache_lock:
            self._generation += 1
            self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        with self._cache_lock:
            self._generation += 1
            keys = [k for k, (rid, _) in self._cache.items() if rid == recording_id]
            for k in keys:
                self._cache.pop(k, None)
            return len(keys)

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
        with self._cache_lock:
            generation = self._generation
        lease = (self._coordinator.acquire("interactive", control.check_cancelled)
                 if self._coordinator is not None else nullcontext())
        with lease:
            control.check_cancelled()
            return self._analyze(recording_id, request, request_id, control, generation)

    def _analyze(self, recording_id: str, request: PacAnalyzeRequest, request_id: str | None,
                 control: PacExecutionControl, generation: int) -> PacAnalyzeResponse:
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        if not any(canonical_channel_key(name) not in NON_CORTICAL_CHANNEL_KEYS for name in scientific):
            raise PacUnavailableError("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")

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
        storage_dir = getattr(self._recordings, "storage_dir", None)
        roles = (
            resolve_recording_roles(storage_dir, target_recording)
            if (storage_dir is not None and hasattr(target_recording, "extension"))
            else ()
        )
        roles_sig = str(role_fingerprint(storage_dir, target_recording) or "") if roles else ""
        cache_key = self._build_cache_key(
            recording_id, str(getattr(getattr(prepared, "contract", None), "identity", None)
                or getattr(prepared, "source_identity", "") or ""), roles_sig, request,
        )
        with self._cache_lock:
            control.check_cancelled()
            if generation != self._generation:
                raise PacUnavailableError("PAC_SOURCE_INVALIDATED", "计算期间输入已更新，请重新计算。")
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                response = cached[1].model_copy(deep=True)
                response.provenance["request_id"] = request_id
                return response

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample = int(np.floor(request.start_s * sfreq))
        end_sample = min(total_samples, start_sample + int(round(request.window_s * sfreq)))
        if start_sample >= total_samples or end_sample <= start_sample:
            raise PacUnavailableError("WINDOW_OUT_OF_RANGE", "请求的 PAC 分析时间窗超出记录有效范围。")

        cortical_indices: list[int] = []
        cortical_channels: list[str] = []
        excluded_non_cortical: list[str] = [r.name for r in roles if not r.identity.is_eeg_primary]
        seen_excluded = {c.casefold() for c in excluded_non_cortical}

        for idx, ch_name in enumerate(prepared.channel_names):
            ch_fold = ch_name.casefold()
            if ch_fold not in scientific or canonical_channel_key(ch_name) in NON_CORTICAL_CHANNEL_KEYS:
                if ch_fold not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                    seen_excluded.add(ch_fold)
                continue
            cortical_indices.append(idx)
            cortical_channels.append(ch_name)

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

        selected_set = {c.casefold() for c in selected_channels}
        reject_active = art_spec is not None and art_spec.policy == "reject"
        rejected_rel: list[tuple[int, int]] = []
        channel_rejected_rel: dict[str, list[tuple[int, int]]] = {}
        for seg in getattr(prepared, "artifact_intervals", ()) or ():
            seg_chs = {str(c).casefold() for c in (getattr(seg, "channels", ()) or ())}
            if seg_chs and not (seg_chs & selected_set):
                continue
            if reject_active:
                s = max(0, int(seg.start_sample) - start_sample)
                e = min(end_sample - start_sample, int(seg.end_sample) - start_sample)
                if e > s:
                    if not seg_chs:
                        rejected_rel.append((s, e))
                    else:
                        for ch in seg_chs & selected_set:
                            channel_rejected_rel.setdefault(ch, []).append((s, e))

        window_values_v = np.asarray(prepared.data[start_sample:end_sample, selected_indices], dtype=np.float64)
        res = compute_pac_comodulogram(
            window_values_v,
            sfreq,
            selected_channels,
            bad_intervals_samples=rejected_rel,
            channel_bad_intervals_samples=channel_rejected_rel,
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

        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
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
        effective_ev = build_effective_evidence_v1(
            analysis_request=request,
            recording_id=recording_id, source_sha256=getattr(target_recording, "source_sha256", None),
            algorithm_id="pac", algorithm_version=res.algorithm_version,
            requested_start_s=float(request.start_s), requested_end_s=float(request.start_s + request.window_s),
            effective_start_s=start_sample / sfreq, effective_end_s=end_sample / sfreq,
            original_sfreq_hz=sfreq, effective_sfreq_hz=sfreq,
            effective_channels=selected_channels, excluded_channels=excluded_non_cortical,
            selected_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            effective_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=str(getattr(prepared, "source_identity", "") or ""),
            band_id="pac_comodulogram", low_hz=float(request.low_hz), high_hz=float(request.high_hz),
            unit="tort_mi", quality_status="valid", sample_start=start_sample, sample_end=end_sample,
            request_id=request_id,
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
        control.check_cancelled()
        with self._cache_lock:
            control.check_cancelled()
            if generation != self._generation:
                raise PacUnavailableError("PAC_SOURCE_INVALIDATED", "计算期间输入已更新，请重新计算。")
            self._cache[cache_key] = (recording_id, response.model_copy(deep=True))
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self._max_cache_entries:
                self._cache.popitem(last=False)
        return response
