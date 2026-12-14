"""Service orchestrating FOOOF / specparam periodic + aperiodic spectral decomposition."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import logging
import math
import re
from threading import Lock
from typing import Any

import numpy as np

from app.models.specparam_panel import (
    SpecparamAnalyzeRequest,
    SpecparamAnalyzeResponse,
    SpecparamChannelResultDto,
    SpecparamPeakDto,
    SpecparamTopomapDto,
    SpecparamTopomapPointDto,
)
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.scientific.primitives.specparam_decompose import (
    SPECPARAM_PANEL_ALGORITHM_VERSION,
    SpecparamUnavailableError,
    compute_specparam_decomposition,
)
from app.scientific.primitives.specparam_topomap import build_exponent_topomap
from app.services.analysis.connectivity_service import _is_single_electrode_formula
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.electrode_locations import resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import scientific_channel_names
from app.services.recordings.recordings import RecordingService

_CACHE_CAPACITY = 8
_NON_CORTICAL_PATTERN = re.compile(
    r"^(ECG|EKG|EOG|EMG|SPO2|HR|PULSE|RESP|LOC|ROC|HEOG|VEOG|CHIN|LEG|TIB|SNORE|FLOW|PLETH)(?:[\s_-].*|\d.*|$)",
    re.IGNORECASE,
)
logger = logging.getLogger("brain_platform.specparam")


def _installed_specparam_version() -> str:
    try:
        return version("specparam")
    except PackageNotFoundError:
        return "unknown"


def _is_explicit_non_cortical_channel(name: str) -> bool:
    """Exclude clearly labeled auxiliary physiology (including EOG1/ECG1/EMG1) from cortical fitting."""
    key = canonical_channel_key(name)
    return bool(_NON_CORTICAL_PATTERN.match(key) or _NON_CORTICAL_PATTERN.match(str(name).strip()))


class SpecparamService:
    """Computes per-channel FOOOF decomposition + whole-scalp 1/f exponent topomap."""

    def __init__(
        self,
        recordings: RecordingService,
        offline_preprocessing: OfflineScientificPreprocessingService,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._cache_lock = Lock()
        self._cache: OrderedDict[str, tuple[str, SpecparamAnalyzeResponse]] = OrderedDict()

    def clear_caches(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> None:
        with self._cache_lock:
            keys = [k for k, (rec_id, _) in self._cache.items() if rec_id == recording_id]
            for k in keys:
                self._cache.pop(k, None)

    @staticmethod
    def _build_cache_key(
        recording_id: str,
        source_identity: str,
        request: SpecparamAnalyzeRequest,
    ) -> str:
        payload = json.dumps(
            {
                "recording_id": recording_id,
                "source_identity": source_identity,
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
    ) -> SpecparamAnalyzeResponse:
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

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
        )

        cache_key = self._build_cache_key(
            recording_id,
            str(getattr(prepared, "source_identity", "") or ""),
            request,
        )
        with self._cache_lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return cached[1]

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample = int(np.floor(request.start_s * sfreq))
        end_sample = min(total_samples, start_sample + int(round(request.window_s * sfreq)))
        if start_sample >= total_samples or end_sample <= start_sample:
            raise SpecparamUnavailableError("WINDOW_OUT_OF_RANGE", "请求的谱分解时间窗超出记录有效范围。")

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        formulas = provenance_info.get("formulas") or []
        map_positions = provenance_info.get("map_positions") or {}
        map_positions_ci = {str(k).strip().casefold(): v for k, v in map_positions.items()}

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
        excluded_non_cortical: list[str] = []

        for idx, ch_name in enumerate(prepared.channel_names):
            ch_fold = ch_name.casefold()
            if _is_explicit_non_cortical_channel(ch_name):
                excluded_non_cortical.append(ch_name)
                continue
            if ch_fold not in scientific:
                excluded_non_cortical.append(ch_name)
                continue
            if canonical_channel_key(ch_name) in NON_CORTICAL_CHANNEL_KEYS:
                excluded_non_cortical.append(ch_name)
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
                "未检测到有效皮层脑电通道（参考电极及非皮层通道不能参与谱分解）。",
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
        )
        for channel_result in result.channels:
            if not channel_result.success:
                logger.warning(
                    "specparam_channel_fit_failed request_id=%s recording_id=%s channel=%s reason=%s diagnostic=%s",
                    request_id or "unknown",
                    recording_id,
                    channel_result.channel,
                    channel_result.reason,
                    channel_result.diagnostic,
                )

        topomap_payload = build_exponent_topomap(
            result.channels,
            topomap_eligible_labels,
            map_positions,
            lambda: resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME),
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
                r_squared=ch.r_squared,
                mae=ch.mae,
                quality_status=ch.quality_status,
                quality_flags=list(ch.quality_flags),
                signal_quality=ch.signal_quality,
                aperiodic_quality=ch.aperiodic_quality,
                reliable_peak_count=ch.reliable_peak_count,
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
                        snr=pk.snr,
                        subwindow_stability=pk.subwindow_stability,
                        quality_status=pk.quality_status,
                        quality_flags=list(pk.quality_flags),
                    )
                    for pk in ch.peaks
                ],
            )
            for ch in result.channels
        ]

        response = SpecparamAnalyzeResponse(
            recording_id=recording_id,
            requested_start_s=float(request.start_s),
            requested_window_s=float(request.window_s),
            actual_start_s=float(start_sample / sfreq),
            actual_end_s=float(end_sample / sfreq),
            sfreq_hz=sfreq,
            freq_min_hz=result.freq_min_hz,
            freq_max_hz=result.freq_max_hz,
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
                "filter": {
                    "low_hz": request.low_hz,
                    "high_hz": request.high_hz,
                    "notch_hz": request.notch_hz,
                },
                "preprocessing": request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
                "specparam_library_version": _installed_specparam_version(),
                "fit_parameters": {
                    "freq_min_hz": result.freq_min_hz,
                    "freq_max_hz": result.freq_max_hz,
                    "aperiodic_mode": result.aperiodic_mode,
                    "max_n_peaks": request.max_n_peaks,
                    "min_peak_height": request.min_peak_height,
                    "peak_width_min_hz": request.peak_width_min_hz,
                    "peak_width_max_hz": request.peak_width_max_hz,
                    "peak_threshold": request.peak_threshold,
                },
                "welch": {
                    "window": "symmetric_hann",
                    "segment_s": result.welch_window_s,
                    "overlap_fraction": 0.5,
                    "detrend": "per_segment_mean",
                    "segment_rejection": "reject_if_bad_or_nonfinite_sample_in_any_selected_channel",
                },
                "preprocessing_active": preprocessing_active,
                "artifact_policy": artifact_policy,
                "annotated_bad_interval_count": len(annotated_intervals_rel),
                "rejected_bad_interval_count": len(rejected_intervals_rel),
            },
        )

        with self._cache_lock:
            self._cache[cache_key] = (recording_id, response)
            self._cache.move_to_end(cache_key)
            while len(self._cache) > _CACHE_CAPACITY:
                self._cache.popitem(last=False)

        return response
