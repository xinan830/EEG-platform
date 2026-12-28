"""Service orchestration, cortical channel gating, and bounded caching for EEG entropy maps."""

from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from typing import Any

import numpy as np

from app.core.recording_time import analysis_samples
from app.services.analysis.window_rejections import WindowRejections
from app.services.analysis.cortical_inputs import select_cortical_channels, spatial_cache_inputs
from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.models.entropy import (
    EntropyAnalyzeRequest,
    EntropyAnalyzeResponse,
    EntropyChannelResultDto,
    EntropyMetricSummaryDto,
    EntropyTopomapDto,
)
from app.services.analysis.network_preparation import network_spec
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import (
    ENTROPY_MAP_ALGORITHM_VERSION,
    EntropyMetricSummary,
    build_entropy_topomap,
    compute_entropy_complexity_map,
)
from app.services.recordings.electrode_locations import recording_map_coordinates, resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import scientific_channel_names
from app.services.analysis.cortical_inputs import (
    analysis_montage, require_cortical_names, input_identity, attach_request_id,
)
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache

try:
    IMPLEMENTATION_IDENTITY = f"brain-platform-backend-{version('brain-platform-backend')}"
except PackageNotFoundError:
    IMPLEMENTATION_IDENTITY = "brain-platform-backend-0.1.0"


class EntropyUnavailableError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _metric_to_dto(m: EntropyMetricSummary) -> EntropyMetricSummaryDto:
    return EntropyMetricSummaryDto(
        available=m.available,
        quality_status=m.quality_status,
        unavailable_reason=m.unavailable_reason,
        valid_window_count=m.valid_window_count,
        total_window_count=m.total_window_count,
        median=m.median,
        q25=m.q25,
        q75=m.q75,
        iqr=m.iqr,
        min_value=m.min_value,
        max_value=m.max_value,
    )


class EntropyService:
    """Computes normalized PE and SE maps with bounded caching and provenance."""

    def __init__(self, recordings: Any, offline_preprocessing: Any, *, max_cache_entries: int = 24) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._cache = GenerationBoundedResponseCache[EntropyAnalyzeResponse](max_cache_entries)

    def clear_caches(self) -> None:
        self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        return self._cache.invalidate_recording(recording_id)

    @staticmethod
    def _build_cache_key(
        recording_id: str, source_identity: str, roles_sig: str, request: EntropyAnalyzeRequest,
        spatial_inputs: dict,
    ) -> str:
        payload = json.dumps(
            {
                "spatial_inputs": spatial_inputs,
                "algo": ENTROPY_MAP_ALGORITHM_VERSION,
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
        self, recording_id: str, request: EntropyAnalyzeRequest, *, request_id: str | None = None,
        execution_context: Any = None,
    ) -> EntropyAnalyzeResponse:
        check_cancelled = execution_context.check_cancelled if execution_context is not None else lambda: None
        check_cancelled()
        generation = self._cache.snapshot_generation()
        if request.spectral_low_hz >= request.spectral_high_hz:
            raise EntropyUnavailableError("INVALID_SPECTRAL_BAND", "频谱熵下限频率必须小于上限频率。")
        target_recording = analysis_montage(self._recordings, recording_id, request.montage_id)
        scientific = require_cortical_names(
            scientific_channel_names(self._recordings, target_recording), EntropyUnavailableError)

        prep_spec = network_spec(request)
        bad_spec, art_spec, rem_spec = prep_spec.bad_channels, prep_spec.artifact_rejection, prep_spec.artifact_removal
        prepared = self._offline_preprocessing.prepare_continuous(
            target_recording, low_hz=request.low_hz, high_hz=request.high_hz, notch_hz=request.notch_hz,
            preprocessing_spec=prep_spec, execution_context=execution_context)
        check_cancelled()

        roles, roles_sig, source_id = input_identity(self._recordings, target_recording, prepared)
        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        cache_key = self._build_cache_key(
            recording_id, source_id, roles_sig, request,
            spatial_cache_inputs(provenance_info, prepared.channel_names, scientific),
        )
        cached = self._cache.get(cache_key, generation)
        if cached is not None:
            check_cancelled()
            return attach_request_id(cached, request_id)

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample, end_sample = analysis_samples(
            request.start_s, sfreq, total_samples, window_s=request.window_s,
        )
        if start_sample >= total_samples or end_sample <= start_sample:
            raise EntropyUnavailableError("WINDOW_OUT_OF_RANGE", "请求的熵值分析时间窗超出记录有效范围。")

        map_positions = provenance_info.get("map_positions") or {}
        selection = select_cortical_channels(
            prepared.channel_names, scientific, provenance_info,
            (r.name for r in roles if not r.identity.is_eeg_primary),
            require_single=False, check_cancelled=check_cancelled,
        )
        selected_indices, selected_channels = selection.indices, selection.channels
        topomap_eligible_labels, excluded_non_cortical = selection.labels, selection.excluded

        if not selected_channels:
            raise EntropyUnavailableError("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")

        reject_active = art_spec is not None and art_spec.policy == "reject"
        rejected = WindowRejections.resolve(
            (getattr(prepared, "artifact_intervals", ()) or ()) if reject_active else (),
            selected_channels, start_sample, end_sample,
        )

        window_values_v = np.asarray(prepared.data[start_sample:end_sample, selected_indices], dtype=np.float64)
        try:
            result = compute_entropy_complexity_map(
                window_values_v,
                sfreq,
                selected_channels,
                bad_intervals_samples=rejected.shared,
                channel_bad_intervals_samples=rejected.by_channel,
                window_s=request.segment_window_s,
                step_s=request.segment_step_s,
                min_valid_windows=request.min_valid_windows,
                perm_order=request.perm_order,
                perm_delay=request.perm_delay,
                spectral_low_hz=request.spectral_low_hz,
                spectral_high_hz=request.spectral_high_hz,
                check_cancelled=check_cancelled,
            )
        except ValueError as exc:
            msg = str(exc)
            code = msg.split(":", 1)[0] if ":" in msg else "ENTROPY_UNAVAILABLE"
            raise EntropyUnavailableError(code, msg.split(":", 1)[-1].strip()) from exc

        geometry = provenance_info.get("electrode_geometry")
        if geometry:
            projected = recording_map_coordinates(geometry, list(topomap_eligible_labels.values()))
            map_positions = {label: {"status": "available", "x": xy[0], "y": xy[1]} for label, xy in projected.items()}

        def _std_loader():
            return {} if geometry else resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME)

        pe_map = EntropyTopomapDto(**build_entropy_topomap(
            result.channels, "permutation_entropy", topomap_eligible_labels, map_positions, _std_loader,
        ))
        se_map = EntropyTopomapDto(**build_entropy_topomap(
            result.channels, "spectral_entropy", topomap_eligible_labels, map_positions, _std_loader,
        ))

        warnings: list[str] = []
        if not any(spec is not None and spec.is_active for spec in (bad_spec, art_spec, rem_spec)):
            warnings.append("当前未启用坏导/坏段/ICA 清洗，伪迹可能影响熵值估计。")

        channel_dtos = [
            EntropyChannelResultDto(
                channel=ch.channel,
                permutation_entropy=_metric_to_dto(ch.permutation_entropy),
                spectral_entropy=_metric_to_dto(ch.spectral_entropy),
            )
            for ch in result.channels
        ]
        pe_valid_chs = sum(1 for c in result.channels if c.permutation_entropy.available)
        se_valid_chs = sum(1 for c in result.channels if c.spectral_entropy.available)

        # The final incomplete segment never enters either entropy estimate.
        end_sample = start_sample + result.covered_samples
        clean_count = rejected.common_clean_samples(window_values_v[:end_sample - start_sample])
        effective_ev = build_effective_evidence_v1(
            effective_clean_duration_s=clean_count / sfreq,
            extra={"clean_duration_basis": "common_finite_unrejected_input"},
            analysis_request=request,
            recording_id=recording_id,
            source_sha256=getattr(target_recording, "source_sha256", None),
            algorithm_id="entropy",
            algorithm_version=result.algorithm_version,
            requested_start_s=float(request.start_s),
            requested_end_s=float(request.start_s + request.window_s),
            effective_start_s=start_sample / sfreq,
            effective_end_s=end_sample / sfreq,
            original_sfreq_hz=sfreq,
            effective_sfreq_hz=sfreq,
            effective_channels=selected_channels,
            excluded_channels=excluded_non_cortical,
            selected_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            effective_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=source_id,
            band_id=f"spectral_{result.spectral_low_hz:g}_{result.spectral_high_hz:g}",
            low_hz=float(result.spectral_low_hz),
            high_hz=float(result.spectral_high_hz),
            unit="normalized_entropy",
            quality_status="valid" if (pe_valid_chs > 0 or se_valid_chs > 0) else "invalid",
            sample_start=start_sample,
            sample_end=end_sample,
            request_id=request_id,
        )
        execution_snapshot = build_execution_snapshot(
            effective_evidence=effective_ev,
            algorithm_label="熵值复杂度",
            signal_processing=extract_signal_processing(
                preprocessing=request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
                filter_low_hz=float(request.low_hz),
                filter_high_hz=float(request.high_hz),
                notch_hz=None if request.notch_hz is None else float(request.notch_hz),
                filter_phase="zero_phase",
                preprocessing_identity=source_id,
            ),
            algorithm_params=[
                SnapshotParamItem("perm_order", "排列熵阶数 m", str(result.perm_order)),
                SnapshotParamItem("perm_delay", "嵌入延迟 τ", str(result.perm_delay)),
                SnapshotParamItem("spectral_band", "谱熵频段", f"{result.spectral_low_hz:g}–{result.spectral_high_hz:g} Hz"),
                SnapshotParamItem("windows", "有效分段", f"{result.total_window_count} ({result.window_s:g} s/步 {result.step_s:g} s)"),
            ],
            input_unit="normalized_entropy",
            scope_kind="window",
            selected_montage_id=request.montage_id,
            warnings=warnings,
        )
        response = EntropyAnalyzeResponse(
            recording_id=recording_id,
            algorithm_version=result.algorithm_version,
            implementation_version=IMPLEMENTATION_IDENTITY,
            antropy_version=result.antropy_version,
            start_s=start_sample / sfreq,
            end_s=end_sample / sfreq,
            sampling_rate_hz=sfreq,
            segment_window_s=result.window_s,
            segment_step_s=result.step_s,
            min_valid_windows=result.min_valid_windows,
            total_window_count=result.total_window_count,
            channel_names=selected_channels,
            excluded_non_cortical_channels=excluded_non_cortical,
            channels=channel_dtos,
            permutation_topomap=pe_map,
            spectral_topomap=se_map,
            warnings=warnings,
            provenance={
                "recording_id": recording_id,
                "request_id": request_id,
                "start_s": start_sample / sfreq,
                "end_s": end_sample / sfreq,
                "window_s": result.window_s,
                "step_s": result.step_s,
                "channel_order": selected_channels,
                "excluded_non_cortical_channels": excluded_non_cortical,
                "effective_reference": provenance_info.get("montage_name") or provenance_info.get("analysis_reference"),
                "montage_id": request.montage_id,
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
                "execution_snapshot": execution_snapshot,
                "filter": {"low_hz": request.low_hz, "high_hz": request.high_hz, "notch_hz": request.notch_hz},
                "preprocessing": request.preprocessing.model_dump(mode="json"),
                "algorithm_version": result.algorithm_version,
                "antropy_version": result.antropy_version,
                "implementation_version": IMPLEMENTATION_IDENTITY,
                "parameters": {
                    "perm_order": result.perm_order,
                    "perm_delay": result.perm_delay,
                    "spectral_low_hz": result.spectral_low_hz,
                    "spectral_high_hz": result.spectral_high_hz,
                    "min_valid_windows": result.min_valid_windows,
                },
                "quality_summary": {
                    "total_windows": result.total_window_count,
                    "pe_valid_channels": pe_valid_chs,
                    "se_valid_channels": se_valid_chs,
                    "total_channels": len(result.channels),
                },
            },
        )
        self._cache.publish_response(cache_key, recording_id, generation, response, execution_context)
        return response
