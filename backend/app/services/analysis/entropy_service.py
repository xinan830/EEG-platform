"""Service orchestration, cortical channel gating, and bounded caching for EEG entropy maps."""

from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from typing import Any

import numpy as np

from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.models.entropy import (
    EntropyAnalyzeRequest,
    EntropyAnalyzeResponse,
    EntropyChannelResultDto,
    EntropyMetricSummaryDto,
    EntropyTopomapDto,
)
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.scientific.primitives import (
    ENTROPY_MAP_ALGORITHM_VERSION,
    EntropyMetricSummary,
    build_entropy_topomap,
    compute_entropy_complexity_map,
)
from app.services.recordings.electrode_locations import recording_map_coordinates, resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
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
    ) -> str:
        payload = json.dumps(
            {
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
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        if not any(canonical_channel_key(name) not in NON_CORTICAL_CHANNEL_KEYS for name in scientific):
            raise EntropyUnavailableError("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")

        bad_spec, art_spec, rem_spec = (
            request.preprocessing.to_specs() if request.preprocessing is not None else (None, None, None)
        )
        prepared = self._offline_preprocessing.prepare_continuous(
            target_recording,
            low_hz=request.low_hz,
            high_hz=request.high_hz,
            notch_hz=request.notch_hz,
            bad_channel_spec=bad_spec if (bad_spec and bad_spec.is_active) else None,
            artifact_rejection_spec=art_spec if (art_spec and art_spec.is_active) else None,
            artifact_removal_spec=rem_spec if (rem_spec and rem_spec.is_active) else None,
            execution_context=execution_context,
        )
        check_cancelled()

        storage_dir = getattr(self._recordings, "storage_dir", None)
        roles = (
            resolve_recording_roles(storage_dir, target_recording)
            if (storage_dir is not None and hasattr(target_recording, "extension"))
            else ()
        )
        roles_sig = str(role_fingerprint(storage_dir, target_recording) or "") if roles else ""
        cache_key = self._build_cache_key(
            recording_id, str(getattr(prepared, "source_identity", "") or ""), roles_sig, request,
        )
        cached = self._cache.get(cache_key, generation)
        if cached is not None:
            check_cancelled()
            cached.provenance["request_id"] = request_id
            return cached

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample = int(np.floor(request.start_s * sfreq))
        end_sample = min(total_samples, start_sample + int(round(request.window_s * sfreq)))
        if start_sample >= total_samples or end_sample <= start_sample:
            raise EntropyUnavailableError("WINDOW_OUT_OF_RANGE", "请求的熵值分析时间窗超出记录有效范围。")

        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        formulas = provenance_info.get("formulas") or []
        map_positions = provenance_info.get("map_positions") or {}
        formula_by_name = {
            str(f["name"]).strip().casefold(): f
            for f in formulas
            if isinstance(f, dict) and f.get("name")
        }

        selected_indices: list[int] = []
        selected_channels: list[str] = []
        topomap_eligible_labels: dict[str, str] = {}
        excluded_non_cortical: list[str] = [r.name for r in roles if not r.identity.is_eeg_primary]
        seen_excluded = {c.casefold() for c in excluded_non_cortical}

        for idx, ch_name in enumerate(prepared.channel_names):
            ch_fold = ch_name.casefold()
            if ch_fold not in scientific or canonical_channel_key(ch_name) in NON_CORTICAL_CHANNEL_KEYS:
                if ch_fold not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                    seen_excluded.add(ch_fold)
                continue
            selected_indices.append(idx)
            selected_channels.append(ch_name)
            formula = formula_by_name.get(ch_fold)
            if formula is not None and formula.get("positive"):
                topomap_eligible_labels[ch_name] = str(formula["positive"]).strip()
            else:
                topomap_eligible_labels[ch_name] = ch_name

        if not selected_channels:
            raise EntropyUnavailableError("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")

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
                        for channel in seg_chs & selected_set:
                            channel_rejected_rel.setdefault(channel, []).append((s, e))

        window_values_v = np.asarray(prepared.data[start_sample:end_sample, selected_indices], dtype=np.float64)
        try:
            result = compute_entropy_complexity_map(
                window_values_v,
                sfreq,
                selected_channels,
                bad_intervals_samples=rejected_rel,
                channel_bad_intervals_samples=channel_rejected_rel,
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

        effective_ev = build_effective_evidence_v1(
            analysis_request=request,
            recording_id=recording_id,
            source_sha256=getattr(target_recording, "source_sha256", None),
            algorithm_id="entropy",
            algorithm_version=result.algorithm_version,
            requested_start_s=float(request.start_s),
            requested_end_s=float(request.start_s + request.window_s),
            effective_start_s=round(start_sample / sfreq, 4),
            effective_end_s=round(end_sample / sfreq, 4),
            original_sfreq_hz=sfreq,
            effective_sfreq_hz=sfreq,
            effective_channels=selected_channels,
            excluded_channels=excluded_non_cortical,
            selected_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            effective_reference=str(provenance_info.get("montage_name") or provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=str(getattr(prepared, "source_identity", "") or ""),
            band_id="spectral_1_40",
            low_hz=float(result.spectral_low_hz),
            high_hz=float(result.spectral_high_hz),
            unit="normalized_entropy",
            quality_status="valid" if (pe_valid_chs > 0 or se_valid_chs > 0) else "invalid",
            sample_start=start_sample,
            sample_end=end_sample,
            request_id=request_id,
        )
        response = EntropyAnalyzeResponse(
            recording_id=recording_id,
            algorithm_version=result.algorithm_version,
            implementation_version=IMPLEMENTATION_IDENTITY,
            antropy_version=result.antropy_version,
            start_s=round(start_sample / sfreq, 4),
            end_s=round(end_sample / sfreq, 4),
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
                "start_s": round(start_sample / sfreq, 4),
                "end_s": round(end_sample / sfreq, 4),
                "window_s": result.window_s,
                "step_s": result.step_s,
                "channel_order": selected_channels,
                "excluded_non_cortical_channels": excluded_non_cortical,
                "effective_reference": provenance_info.get("montage_name") or provenance_info.get("analysis_reference"),
                "montage_id": request.montage_id,
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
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
        publish = lambda: self._cache.put_if_current(cache_key, recording_id, generation, response)
        if execution_context is None:
            publish()
        else:
            execution_context.publish_if_active(publish)
        return response
