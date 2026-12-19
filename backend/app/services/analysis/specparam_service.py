"""Service orchestrating FOOOF / specparam v3.1 decomposition using shared channel roles."""

from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import logging
from typing import Any

import numpy as np

from app.models.specparam_panel import (
    SpecparamAnalyzeRequest,
    SpecparamAnalyzeResponse,
    SpecparamChannelResultDto,
    SpecparamPeakDto,
    SpecparamTopomapDto,
)
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.scientific.primitives import (
    build_exponent_topomap,
    SPECPARAM_PANEL_ALGORITHM_VERSION,
    SpecparamUnavailableError,
    compute_specparam_decomposition,
)
from app.services.analysis.connectivity_service import _is_single_electrode_formula
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.electrode_locations import recording_map_coordinates, resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
)
from app.services.recordings.recordings import RecordingService

_CACHE_CAPACITY = 8
logger = logging.getLogger("brain_platform.specparam")


def _installed_specparam_version() -> str:
    try:
        return version("specparam")
    except PackageNotFoundError:
        return "unknown"


class SpecparamService:
    """Computes per-channel FOOOF v3.1 decomposition + Delaunay-masked exponent topomap."""

    def __init__(
        self,
        recordings: RecordingService,
        offline_preprocessing: OfflineScientificPreprocessingService,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._cache = GenerationBoundedResponseCache[SpecparamAnalyzeResponse](_CACHE_CAPACITY)

    def clear_caches(self) -> None:
        self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> None:
        self._cache.invalidate_recording(recording_id)

    @staticmethod
    def _build_cache_key(
        recording_id: str,
        source_identity: str,
        roles_sig: str,
        request: SpecparamAnalyzeRequest,
    ) -> str:
        payload = json.dumps(
            {
                "recording_id": recording_id,
                "source_identity": source_identity,
                "roles_sig": roles_sig,
                "algorithm_version": SPECPARAM_PANEL_ALGORITHM_VERSION,
                "request": request.model_dump(mode="json"),
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def analyze(
        self,
        recording_id: str,
        request: SpecparamAnalyzeRequest,
        request_id: str | None = None,
        execution_context: Any = None,
    ) -> SpecparamAnalyzeResponse:
        check_cancelled = execution_context.check_cancelled if execution_context is not None else lambda: None
        check_cancelled()
        generation = self._cache.snapshot_generation()
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        if not any(canonical_channel_key(name) not in NON_CORTICAL_CHANNEL_KEYS for name in scientific):
            raise SpecparamUnavailableError("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")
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
        roles = resolve_recording_roles(storage_dir, target_recording) if (storage_dir is not None and hasattr(target_recording, "extension")) else ()
        roles_sig = str(role_fingerprint(storage_dir, target_recording) or "") if roles else ""

        cache_key = self._build_cache_key(
            recording_id,
            str(getattr(prepared, "source_identity", "") or ""),
            roles_sig,
            request,
        )
        cached = self._cache.get(cache_key, generation)
        if cached is not None:
            check_cancelled()
            return cached

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample = int(np.floor(request.start_s * sfreq))
        end_sample = min(total_samples, start_sample + int(round(request.window_s * sfreq)))
        if start_sample >= total_samples or end_sample <= start_sample:
            raise SpecparamUnavailableError("WINDOW_OUT_OF_RANGE", "请求的谱分解时间窗超出记录有效范围。")

        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        formulas = provenance_info.get("formulas") or []
        map_positions = provenance_info.get("map_positions") or {}

        formula_by_name: dict[str, dict[str, Any]] = {}
        duplicate_formulas: set[str] = set()
        for formula in formulas:
            if not isinstance(formula, dict) or not formula.get("name"):
                continue
            key = str(formula["name"]).strip().casefold()
            if key in formula_by_name:
                duplicate_formulas.add(key)
            formula_by_name[key] = formula

        selected_indices: list[int] = []
        selected_channels: list[str] = []
        topomap_eligible_labels: dict[str, str] = {}
        excluded_non_cortical: list[str] = [
            r.name for r in roles if not r.identity.is_eeg_primary
        ]
        seen_excluded = {c.casefold() for c in excluded_non_cortical}

        for idx, ch_name in enumerate(prepared.channel_names):
            check_cancelled()
            ch_fold = ch_name.casefold()
            if ch_fold not in scientific or canonical_channel_key(ch_name) in NON_CORTICAL_CHANNEL_KEYS:
                if ch_fold not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                    seen_excluded.add(ch_fold)
                continue

            is_single_electrode = True
            electrode_label = ch_name
            if formulas:
                formula = formula_by_name.get(ch_fold)
                if ch_fold not in duplicate_formulas and formula is not None and _is_single_electrode_formula(ch_name, formula):
                    electrode_label = str(formula.get("positive", ch_name)).strip()
                else:
                    is_single_electrode = False

            selected_indices.append(idx)
            selected_channels.append(ch_name)
            if is_single_electrode:
                topomap_eligible_labels[ch_name] = electrode_label

        if not selected_channels:
            raise SpecparamUnavailableError(
                "INSUFFICIENT_CORTICAL_CHANNELS",
                "未检测到已确认的有效皮层脑电通道（辅助生理信号、参考及未确认通道不能参与谱分解）。",
            )

        window_v = np.ascontiguousarray(prepared.data[start_sample:end_sample, selected_indices], dtype=np.float64)
        selected_fold = {ch.casefold() for ch in selected_channels}
        annotated_intervals_rel: list[tuple[int, int]] = []
        for seg in getattr(prepared, "artifact_intervals", ()) or ():
            seg_channels = getattr(seg, "channels", ()) or ()
            if seg_channels and not any(str(c).strip().casefold() in selected_fold for c in seg_channels):
                continue
            s = int(getattr(seg, "start_sample", 0))
            e = int(getattr(seg, "end_sample", 0))
            if e > start_sample and s < end_sample:
                annotated_intervals_rel.append((max(0, s - start_sample), min(end_sample - start_sample, e - start_sample)))

        artifact_policy = art_spec.policy if (art_spec is not None and art_spec.is_active) else "none"
        rejected_intervals_rel = annotated_intervals_rel if artifact_policy == "reject" else []

        result = compute_specparam_decomposition(
            window_v,
            sfreq,
            selected_channels,
            freq_min_hz=request.freq_min_hz,
            freq_max_hz=request.freq_max_hz,
            aperiodic_mode=request.aperiodic_mode,
            max_n_peaks=request.max_n_peaks,
            min_peak_height=request.min_peak_height,
            peak_width_min_hz=request.peak_width_min_hz,
            peak_width_max_hz=request.peak_width_max_hz,
            peak_threshold=request.peak_threshold,
            notch_hz=request.notch_hz,
            filter_low_hz=request.low_hz,
            filter_high_hz=request.high_hz,
            bad_intervals_samples=rejected_intervals_rel,
            check_cancelled=check_cancelled,
        )
        check_cancelled()
        for ch_res in result.channels:
            if not ch_res.success:
                logger.warning(
                    "specparam_channel_fit_failed request_id=%s recording_id=%s channel=%s reason=%s diagnostic=%s",
                    request_id or "unknown",
                    recording_id,
                    ch_res.channel,
                    ch_res.reason,
                    ch_res.diagnostic,
                )

        geometry = provenance_info.get("electrode_geometry")
        if geometry:
            # Recorded coordinates and the standard template have different projections.
            projected = recording_map_coordinates(geometry, list(topomap_eligible_labels.values()))
            map_positions = {label: {"status": "available", "x": xy[0], "y": xy[1]}
                             for label, xy in projected.items()}
        topomap_payload = build_exponent_topomap(
            result.channels,
            topomap_eligible_labels,
            map_positions,
            lambda: {} if geometry else resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME),
            effective_duration_s=result.effective_duration_s,
            min_duration_s=result.thresholds.exploratory_max_duration_s,
        )
        topomap = SpecparamTopomapDto(**topomap_payload)

        warnings = list(result.warnings)
        preprocessing_active = any(spec is not None and spec.is_active for spec in (bad_spec, art_spec, rem_spec))
        if not preprocessing_active:
            warnings.append("当前未启用坏导/坏段/ICA 清洗，肌电或眼电伪迹可能影响非周期指数与候选周期峰拟合。")

        channel_dtos = [
            SpecparamChannelResultDto(
                channel=ch.channel,
                success=ch.success,
                reason=ch.reason,
                offset=ch.offset,
                exponent=ch.exponent,
                knee=ch.knee,
                knee_freq_hz=ch.knee_freq_hz,
                exponent_ci_low=ch.exponent_ci_low,
                exponent_ci_high=ch.exponent_ci_high,
                r_squared=ch.r_squared,
                mae=ch.mae,
                quality_status=ch.quality_status,
                quality_flags=list(ch.quality_flags),
                signal_quality=ch.signal_quality,
                aperiodic_quality=ch.aperiodic_quality,
                periodic_quality=ch.periodic_quality,
                model_quality=ch.model_quality,
                reliable_peak_count=ch.reliable_peak_count,
                transient_peak_count=ch.transient_peak_count,
                valid_subwindow_count=ch.valid_subwindow_count,
                original_log10=list(ch.original_log10),
                modeled_log10=list(ch.modeled_log10),
                aperiodic_log10=list(ch.aperiodic_log10),
                flattened_log10=list(ch.flattened_log10),
                peaks=[
                    SpecparamPeakDto(
                        band=pk.band,
                        color_hex=pk.color_hex,
                        center_freq_hz=pk.center_freq_hz,
                        power_log10=pk.power_log10,
                        bandwidth_hz=pk.bandwidth_hz,
                        sigma_hz=pk.sigma_hz,
                        curve_log10=list(pk.curve_log10),
                        peak_to_residual_ratio=pk.peak_to_residual_ratio,
                        peak_presence_ratio=pk.peak_presence_ratio,
                        center_frequency_std_hz=pk.center_frequency_std_hz,
                        valid_subwindow_count=pk.valid_subwindow_count,
                        temporal_stability=pk.temporal_stability,
                        quality_status=pk.quality_status,
                        quality_flags=list(pk.quality_flags),
                    )
                    for pk in ch.peaks
                ],
            )
            for ch in result.channels
        ]

        role_sources = sorted({r.identity_source for r in roles if r.identity.is_eeg_primary})
        identity_source = role_sources[0] if len(role_sources) == 1 else (",".join(role_sources) or "unknown")
        valid_subwindows = max((ch.valid_subwindow_count for ch in result.channels), default=0)

        effective_ev = build_effective_evidence_v1(
            analysis_request=request,
            recording_id=recording_id, source_sha256=getattr(target_recording, "source_sha256", None), algorithm_id="specparam", algorithm_version=SPECPARAM_PANEL_ALGORITHM_VERSION,
            requested_start_s=float(request.start_s), requested_end_s=float(request.start_s + request.window_s), effective_start_s=float(start_sample / sfreq), effective_end_s=float(end_sample / sfreq),
            original_sfreq_hz=sfreq, effective_sfreq_hz=sfreq, effective_channels=selected_channels, excluded_channels=excluded_non_cortical,
            selected_reference=str(provenance_info.get("analysis_reference") or ""), effective_reference=str(provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=str(getattr(prepared, "source_identity", "") or ""), band_id=f"{request.aperiodic_mode}_{result.effective_freq_min_hz:g}_{result.effective_freq_max_hz:g}",
            low_hz=float(result.effective_freq_min_hz), high_hz=float(result.effective_freq_max_hz), unit="uV^2/Hz", quality_status="valid",
            sample_start=start_sample, sample_end=end_sample, effective_clean_duration_s=float(result.effective_duration_s), request_id=request_id)
        response = SpecparamAnalyzeResponse(
            recording_id=recording_id,
            requested_start_s=float(request.start_s),
            requested_window_s=float(request.window_s),
            actual_start_s=float(start_sample / sfreq),
            actual_end_s=float(end_sample / sfreq),
            effective_duration_s=result.effective_duration_s,
            sfreq_hz=sfreq,
            freq_min_hz=result.effective_freq_min_hz,
            freq_max_hz=result.effective_freq_max_hz,
            requested_freq_min_hz=result.requested_freq_min_hz,
            requested_freq_max_hz=result.requested_freq_max_hz,
            effective_freq_min_hz=result.effective_freq_min_hz,
            effective_freq_max_hz=result.effective_freq_max_hz,
            frequency_resolution_hz=result.frequency_resolution_hz,
            aperiodic_mode=result.aperiodic_mode,
            clean_segment_count=result.clean_segment_count,
            total_segment_count=result.total_segment_count,
            welch_window_s=result.welch_window_s,
            freqs_hz=list(result.freqs_hz),
            channel_names=selected_channels,
            excluded_non_cortical_channels=excluded_non_cortical,
            channels=channel_dtos,
            exponent_topomap=topomap,
            warnings=warnings,
            algorithm_version=SPECPARAM_PANEL_ALGORITHM_VERSION,
            provenance={
                "psd_unit": "uV^2/Hz",
                "spectrum_scale": "log10",
                "source_identity": str(getattr(prepared, "source_identity", "") or ""),
                "montage_id": request.montage_id,
                "channel_identity_source": identity_source,
                "quality_thresholds": result.thresholds.to_dict(),
                "channel_identity_sha256": roles_sig or None,
                "filter": {"low_hz": request.low_hz, "high_hz": request.high_hz, "notch_hz": request.notch_hz},
                "analysis_reference": provenance_info.get("analysis_reference"),
                "preprocessing": request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
                "fit_parameters": {
                    "requested_freq_min_hz": request.freq_min_hz, "requested_freq_max_hz": request.freq_max_hz,
                    "effective_freq_min_hz": result.effective_freq_min_hz,
                    "effective_freq_max_hz": result.effective_freq_max_hz,
                    "aperiodic_mode": request.aperiodic_mode, "max_n_peaks": request.max_n_peaks,
                    "min_peak_height": request.min_peak_height, "peak_threshold": request.peak_threshold,
                    "peak_width_min_hz": request.peak_width_min_hz, "peak_width_max_hz": request.peak_width_max_hz,
                },
                "welch": {"window": "periodic_hann", "segment_s": result.welch_window_s,
                          "overlap_fraction": 0.5, "detrend": "per_segment_mean",
                          "duration_basis": "union_of_accepted_segments"},
                "peak_validation": {"assignment": "one_to_one_per_block", "strength": "gaussian_height_over_residual_mad",
                                    "block_baseline": "knee" if request.aperiodic_mode == "knee" else "trimmed_linear"},
                "exponent_interval_method": "approximate_95pct_delete_one_block_jackknife_t",
                "geometry_source": "recorded" if geometry else "montage_or_standard",
                "effective_duration_s": result.effective_duration_s,
                "valid_subwindow_count": valid_subwindows,
                "spatial_coverage_ratio": topomap.spatial_coverage_ratio,
                "algorithm_version": SPECPARAM_PANEL_ALGORITHM_VERSION,
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
                "specparam_library_version": _installed_specparam_version(),
                "preprocessing_active": preprocessing_active,
                "artifact_policy": artifact_policy,
                "annotated_bad_interval_count": len(annotated_intervals_rel),
                "rejected_bad_interval_count": len(rejected_intervals_rel),
            },
        )

        publish = lambda: self._cache.put_if_current(cache_key, recording_id, generation, response)
        if execution_context is None:
            publish()
        else:
            execution_context.publish_if_active(publish)

        return response
