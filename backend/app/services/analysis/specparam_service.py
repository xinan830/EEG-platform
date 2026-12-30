"""Service orchestrating FOOOF / specparam v3.1 decomposition using shared channel roles."""

from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import logging
from typing import Any

import numpy as np

from app.core.recording_time import analysis_samples
from app.services.analysis.cortical_inputs import select_cortical_channels, spatial_cache_inputs
from app.models.specparam_panel import (
    SpecparamAnalyzeRequest,
    SpecparamAnalyzeResponse,
    SpecparamChannelResultDto,
    SpecparamPeakDto,
    SpecparamTopomapDto,
)
from app.services.analysis.network_preparation import network_spec
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import (
    SPECPARAM_PANEL_ALGORITHM_VERSION, SpecparamUnavailableError,
    build_exponent_topomap, compute_specparam_decomposition,
)
from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.electrode_locations import recording_map_coordinates, resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import scientific_channel_names
from app.services.analysis.cortical_inputs import (
    analysis_montage, require_cortical_names, input_identity, attach_request_id,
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
        spatial_inputs: dict,
    ) -> str:
        payload = json.dumps(
            {
                "spatial_inputs": spatial_inputs,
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
        target_recording = analysis_montage(self._recordings, recording_id, request.montage_id)
        scientific = require_cortical_names(
            scientific_channel_names(self._recordings, target_recording), SpecparamUnavailableError)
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
            raise SpecparamUnavailableError("WINDOW_OUT_OF_RANGE", "请求的谱分解时间窗超出记录有效范围。")

        map_positions = provenance_info.get("map_positions") or {}
        selection = select_cortical_channels(
            prepared.channel_names, scientific, provenance_info,
            (r.name for r in roles if not r.identity.is_eeg_primary),
            require_single=False, check_cancelled=check_cancelled,
        )
        selected_indices, selected_channels = selection.indices, selection.channels
        topomap_eligible_labels, excluded_non_cortical = selection.labels, selection.excluded

        if not selected_channels:
            raise SpecparamUnavailableError(
                "INSUFFICIENT_CORTICAL_CHANNELS",
                "未检测到已确认的有效皮层脑电通道（辅助生理信号、参考及未确认通道不能参与谱分解）。",
            )

        window_v = np.ascontiguousarray(prepared.data[start_sample:end_sample, selected_indices], dtype=np.float64)
        selected_fold = {ch.casefold() for ch in selected_channels}
        global_intervals_rel: list[tuple[int, int]] = []
        ch_intervals_rel: dict[str, list[tuple[int, int]]] = {}
        annotated_count = 0
        for seg in getattr(prepared, "artifact_intervals", ()) or ():
            seg_chs = {str(c).strip().casefold() for c in (getattr(seg, "channels", ()) or ())}
            if seg_chs and not (seg_chs & selected_fold):
                continue
            s, e = max(0, int(getattr(seg, "start_sample", 0)) - start_sample), min(end_sample - start_sample, int(getattr(seg, "end_sample", 0)) - start_sample)
            if e <= s:
                continue
            annotated_count += 1
            if not seg_chs:
                global_intervals_rel.append((s, e))
            else:
                for ch_key in seg_chs & selected_fold:
                    ch_intervals_rel.setdefault(ch_key, []).append((s, e))
        artifact_policy = art_spec.policy if (art_spec is not None and art_spec.is_active) else "none"
        rej_global = global_intervals_rel if artifact_policy == "reject" else []
        rej_ch = ch_intervals_rel if artifact_policy == "reject" else {}
        kw = dict(freq_min_hz=request.freq_min_hz, freq_max_hz=request.freq_max_hz, aperiodic_mode=request.aperiodic_mode,
                  max_n_peaks=request.max_n_peaks, min_peak_height=request.min_peak_height,
                  peak_width_min_hz=request.peak_width_min_hz, peak_width_max_hz=request.peak_width_max_hz,
                  peak_threshold=request.peak_threshold, notch_hz=request.notch_hz,
                  filter_low_hz=request.low_hz, filter_high_hz=request.high_hz, check_cancelled=check_cancelled)
        if not rej_ch:
            result = compute_specparam_decomposition(window_v, sfreq, selected_channels, bad_intervals_samples=rej_global, **kw)
        else:
            from dataclasses import replace as _replace
            merged, base_res = {}, None
            clean_idx = [i for i, c in enumerate(selected_channels) if c.casefold() not in rej_ch]
            if clean_idx:
                base_res = compute_specparam_decomposition(window_v[:, clean_idx], sfreq, [selected_channels[i] for i in clean_idx], bad_intervals_samples=rej_global, **kw)
                merged.update({ch.channel.casefold(): ch for ch in base_res.channels})
            for i, c in enumerate(selected_channels):
                if c.casefold() in rej_ch:
                    sub = compute_specparam_decomposition(window_v[:, [i]], sfreq, [c], bad_intervals_samples=[*rej_global, *rej_ch[c.casefold()]], **kw)
                    base_res = base_res or sub
                    merged[c.casefold()] = sub.channels[0]
                    if sub.effective_duration_s < base_res.effective_duration_s:
                        base_res = _replace(base_res, effective_duration_s=sub.effective_duration_s)
                    if sub.clean_segment_count < base_res.clean_segment_count:
                        base_res = _replace(base_res, clean_segment_count=sub.clean_segment_count)
            result = _replace(base_res, channels=tuple(merged[c.casefold()] for c in selected_channels))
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
            preprocessing_identity=source_id, band_id=f"{request.aperiodic_mode}_{result.effective_freq_min_hz:g}_{result.effective_freq_max_hz:g}",
            low_hz=float(result.effective_freq_min_hz), high_hz=float(result.effective_freq_max_hz), unit="uV^2/Hz", quality_status="valid",
            sample_start=start_sample, sample_end=end_sample, effective_clean_duration_s=float(result.effective_duration_s), request_id=request_id)
        r2_vals = [float(ch.r_squared) for ch in result.channels if ch.r_squared is not None]
        err_vals = [float(ch.mae) for ch in result.channels if ch.mae is not None]
        mean_r2 = f"{sum(r2_vals) / len(r2_vals):.3f}" if r2_vals else "—"
        mean_err = f"{sum(err_vals) / len(err_vals):.3f}" if err_vals else "—"
        execution_snapshot = build_execution_snapshot(
            effective_evidence=effective_ev,
            algorithm_label="FOOOF 谱分解",
            signal_processing=extract_signal_processing(
                preprocessing=request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
                filter_low_hz=float(request.low_hz),
                filter_high_hz=float(request.high_hz),
                notch_hz=None if request.notch_hz is None else float(request.notch_hz),
                filter_phase="zero_phase",
                preprocessing_identity=source_id,
            ),
            algorithm_params=[
                SnapshotParamItem("fit_range", "拟合范围", f"{result.effective_freq_min_hz:g}–{result.effective_freq_max_hz:g} Hz"),
                SnapshotParamItem("aperiodic_mode", "非周期模式", str(result.aperiodic_mode)),
                SnapshotParamItem("max_n_peaks", "最大峰数", str(request.max_n_peaks)),
                SnapshotParamItem("mean_r2", "平均 R²", mean_r2),
                SnapshotParamItem("mean_error", "平均拟合误差 (MAE)", mean_err),
            ],
            input_unit="µV²/Hz",
            scope_kind="window",
            selected_montage_id=request.montage_id,
            warnings=warnings,
        )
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
                "source_identity": source_id,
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
                "execution_snapshot": execution_snapshot,
                "specparam_library_version": _installed_specparam_version(),
                "preprocessing_active": preprocessing_active,
                "artifact_policy": artifact_policy,
                "annotated_bad_interval_count": annotated_count,
                "rejected_bad_interval_count": (len(rej_global) + sum(len(v) for v in rej_ch.values())),
            },
        )

        self._cache.publish_response(cache_key, recording_id, generation, response, execution_context)
        return response
