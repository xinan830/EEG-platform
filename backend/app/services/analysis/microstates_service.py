"""Service orchestrating EEG microstates analysis on preprocessed recordings."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np

from app.core.recording_time import analysis_samples
from app.services.analysis.microstates_snapshot import build_microstates_execution_snapshot
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.models.microstates import (
    MicrostateClassSummary,
    MicrostatesAnalyzeRequest,
    MicrostatesAnalyzeResponse,
    MicrostateSegmentRun,
    MicrostateTopomapPoint,
)
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.scientific.primitives import (
    MICROSTATES_ALGORITHM_VERSION,
    MICROSTATES_LABEL_SEMANTICS,
    MICROSTATES_SMOOTHING_FACTOR,
    MicrostatesUnavailableError,
    compute_microstates,
)
from app.services.analysis.microstates_reference import (
    microstate_sites,
    microstates_reference_identity,
    microstates_reference_profile_id,
    resolve_selected_microstates_reference,
)
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from app.scientific.primitives import idw_geometry
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.electrode_locations import resolve_montage_2d_coordinates
from app.services.analysis.cortical_inputs import spatial_cache_inputs, cortical_roles
from app.services.recordings.recording_channel_roles import scientific_channel_names
from app.services.recordings.recordings import RecordingService

_GRID_SIZE = 65
_HEAD_RADIUS = 1.0
_CACHE_CAPACITY = 8


def _interpolate_microstate_grid(
    coords_xy: tuple[tuple[float, float], ...],
    values_uv: tuple[float, ...],
) -> list[list[float | None]]:
    weights_norm, exact_any, exact_index, inside = idw_geometry(
        _GRID_SIZE,
        _HEAD_RADIUS,
        coords_xy,
    )
    samples = np.asarray(values_uv, dtype=np.float64)
    interpolated = weights_norm @ samples
    values_flat = np.where(exact_any, samples[exact_index], interpolated).tolist()
    return [
        [
            float(values_flat[idx]) if inside[idx] else None
            for idx in range(row * _GRID_SIZE, (row + 1) * _GRID_SIZE)
        ]
        for row in range(_GRID_SIZE)
    ]


class MicrostatesService:
    """Computes resting-state EEG microstates on shared offline preprocessing."""

    def __init__(
        self,
        recordings: RecordingService,
        offline_preprocessing: OfflineScientificPreprocessingService,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._cache = GenerationBoundedResponseCache[MicrostatesAnalyzeResponse](_CACHE_CAPACITY)

    def clear_caches(self) -> None:
        self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> None:
        self._cache.invalidate_recording(recording_id)

    @staticmethod
    def _build_cache_key(
        recording_id: str,
        source_identity: str | None,
        request: MicrostatesAnalyzeRequest,
        reference_identity: str,
        effective_montage_id: str | None,
        spatial_inputs: dict,
    ) -> str:
        payload = json.dumps(
            {
                "recording_id": recording_id,
                "source_identity": source_identity or "",
                "reference_identity": reference_identity,
                "algorithm_version": MICROSTATES_ALGORITHM_VERSION,
                "request": request.model_dump(mode="json"),
                "montage_id": effective_montage_id,
                "spatial_inputs": spatial_inputs,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def analyze(
        self,
        recording_id: str,
        request: MicrostatesAnalyzeRequest,
        *,
        execution_context: Any = None,
        request_id: str | None = None,
    ) -> MicrostatesAnalyzeResponse:
        check_cancelled = execution_context.check_cancelled if execution_context is not None else lambda: None
        check_cancelled()
        generation = self._cache.snapshot_generation()
        recording = self._recordings.require_recording(recording_id)
        effective_montage_id = request.montage_id or recording.selected_montage_id
        target_recording = (
            self._recordings.select_analysis_montage(recording, effective_montage_id)
            if effective_montage_id
            else recording
        )
        provenance_info = self._recordings.analysis_signal_provenance(target_recording)
        montage_catalogue = getattr(recording, "montage_catalogue", ()) or ()
        if effective_montage_id:
            apply_algorithm_average_reference, configured_labels, reference_source, reference_mode = (
                resolve_selected_microstates_reference(provenance_info.get("formulas") or ())
            )
        else:
            apply_algorithm_average_reference = True
            configured_labels = ()
            reference_source = "microstates_algorithm_fallback"
            reference_mode = "algorithm_average_reference"
        shared = microstate_sites(provenance_info, target_recording.channels)
        reference_identity = microstates_reference_identity(
            effective_montage_id, montage_catalogue, configured_labels,
        )

        bad_spec, art_spec, rem_spec = (
            request.preprocessing.to_specs() if request.preprocessing is not None else (None, None, None)
        )
        from .network_preparation import network_spec
        prepared = self._offline_preprocessing.prepare_continuous(
            target_recording,
            low_hz=request.low_hz,
            high_hz=request.high_hz,
            notch_hz=request.notch_hz,
            preprocessing_spec=network_spec(request),
            raw_unprojected=False,
            execution_context=execution_context,
        )
        check_cancelled()

        scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
        cache_key = self._build_cache_key(
            recording_id,
            str(getattr(getattr(prepared, "contract", None), "identity", None) or getattr(prepared, "source_identity", "")),
            request,
            reference_identity,
            effective_montage_id,
            spatial_cache_inputs(provenance_info, prepared.channel_names, scientific),
        )
        cached = self._cache.get(cache_key, generation)
        if cached is not None:
            check_cancelled()
            return cached

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        start_sample, end_sample = analysis_samples(
            request.start_s, sfreq, total_samples, window_s=request.window_s,
        )
        if start_sample >= total_samples or end_sample <= start_sample:
            raise MicrostatesUnavailableError(
                "WINDOW_OUT_OF_RANGE",
                "请求的微状态分析时间窗超出记录有效范围。",
            )

        map_positions = provenance_info.get("map_positions") or {}
        map_positions_ci = {str(k).strip().casefold(): v for k, v in map_positions.items()}
        standard_2d: dict[str, tuple[float, float]] | None = None

        cortical_indices: list[int] = []
        cortical_channels: list[str] = []
        roles = cortical_roles(self._recordings, target_recording)
        excluded_non_cortical: list[str] = [r.name for r in roles if not r.identity.is_eeg_primary]
        seen_excluded = {c.casefold() for c in excluded_non_cortical}
        coords_list: list[tuple[float, float]] = []

        for idx, ch_name in enumerate(prepared.channel_names):
            check_cancelled()
            ch_fold = ch_name.casefold()
            if ch_fold not in scientific:
                if ch_fold not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                continue
            electrode_label = shared.get(ch_fold, ch_name)
            if canonical_channel_key(electrode_label) in NON_CORTICAL_CHANNEL_KEYS:
                if ch_fold not in seen_excluded:
                    excluded_non_cortical.append(ch_name)
                continue
            pos = map_positions_ci.get(electrode_label.casefold()) or map_positions_ci.get(ch_fold)
            xy_pair: tuple[float, float] | None = None
            if isinstance(pos, dict) and pos.get("status") == "available":
                x, y = pos.get("x"), pos.get("y")
                if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                    xy_pair = (float(x), float(y))
            if xy_pair is None:
                if standard_2d is None:
                    standard_2d = resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME)
                canonical = canonical_channel_key(electrode_label)
                xy_pair = standard_2d.get(canonical) or standard_2d.get(canonical.casefold()) or standard_2d.get(
                    electrode_label.casefold()
                )
            if xy_pair is None:
                excluded_non_cortical.append(ch_name)
                continue

            cortical_indices.append(idx)
            cortical_channels.append(ch_name)
            coords_list.append(xy_pair)

        coords_tuple = tuple(coords_list)
        coords_xy = np.asarray(coords_list, dtype=np.float64) if coords_list else np.zeros((0, 2), dtype=np.float64)
        window_v = np.ascontiguousarray(prepared.data[start_sample:end_sample, cortical_indices], dtype=np.float64)

        bad_intervals_rel: list[tuple[int, int]] = []
        selected = {ch.casefold() for ch in cortical_channels}
        rejected = art_spec is not None and art_spec.policy == "reject"
        for seg in (getattr(prepared, "artifact_intervals", ()) or ()) if rejected else ():
            affected = getattr(seg, "channels", ()) or ()
            if affected and selected.isdisjoint(ch.casefold() for ch in affected):
                continue
            s = int(getattr(seg, "start_sample", 0))
            e = int(getattr(seg, "end_sample", 0))
            if e > start_sample and s < end_sample:
                bad_intervals_rel.append((max(0, s - start_sample), min(end_sample - start_sample, e - start_sample)))

        result = compute_microstates(
            window_v,
            sfreq,
            cortical_channels,
            coords_xy,
            n_clusters=request.n_clusters,
            bandpass=request.bandpass,
            min_segment_ms=request.min_segment_ms,
            smooth_window_ms=request.smooth_window_ms,
            bad_intervals_samples=bad_intervals_rel,
            apply_average_reference=apply_algorithm_average_reference,
            check_cancelled=check_cancelled,
        )
        check_cancelled()

        warnings = list(result.warnings)
        preprocessing_active = any(spec is not None and spec.is_active for spec in (bad_spec, art_spec, rem_spec))
        if not preprocessing_active:
            warnings.append("当前未启用坏导/坏段/ICA 清洗，眼电或肌电尖峰可能影响微状态模板，建议先在「科学预处理」中完成清洗。")

        class_summaries: list[MicrostateClassSummary] = []
        for cls in result.classes:
            points = [
                MicrostateTopomapPoint(
                    channel=ch,
                    x=xy[0],
                    y=xy[1],
                    value_uv=val,
                )
                for ch, xy, val in zip(cortical_channels, coords_tuple, cls.channel_values_uv, strict=True)
            ]
            grid_values = _interpolate_microstate_grid(coords_tuple, cls.channel_values_uv)
            class_summaries.append(
                MicrostateClassSummary(
                    index=cls.index,
                    label=cls.label,
                    title=cls.title,
                    color_hex=cls.color_hex,
                    gev=cls.gev,
                    mean_duration_ms=cls.mean_duration_ms,
                    occurrence_hz=cls.occurrence_hz,
                    coverage_ratio=cls.coverage_ratio,
                    channel_values_uv=list(cls.channel_values_uv),
                    points=points,
                    grid_width=_GRID_SIZE,
                    grid_height=_GRID_SIZE,
                    grid_values=grid_values,
                )
            )

        bp = [1.0, 40.0] if request.bandpass == "1-40" else [2.0, 20.0]
        effective_ev = build_effective_evidence_v1(
            analysis_request=request,
            recording_id=recording_id, source_sha256=getattr(target_recording, "source_sha256", None),
            algorithm_id="microstates", algorithm_version=MICROSTATES_ALGORITHM_VERSION,
            requested_start_s=float(request.start_s), requested_end_s=float(request.start_s + request.window_s),
            effective_start_s=float(start_sample / sfreq), effective_end_s=float(end_sample / sfreq),
            original_sfreq_hz=sfreq, effective_sfreq_hz=result.sfreq_effective_hz,
            effective_channels=cortical_channels, excluded_channels=excluded_non_cortical,
            selected_reference=reference_source,
            effective_reference="algorithm_average_reference_cortical" if apply_algorithm_average_reference else "selected_montage_reference",
            preprocessing_identity=str(getattr(prepared, "source_identity", "") or ""),
            band_id=request.bandpass, low_hz=bp[0], high_hz=bp[1], unit="gev_uV",
            quality_status="valid" if result.used_gfp_peak_count > 0 else "invalid",
            sample_start=start_sample, sample_end=end_sample, effective_clean_duration_s=result.clean_duration_s,
            request_id=request_id,
        )
        execution_snapshot = build_microstates_execution_snapshot(
            effective_evidence=effective_ev,
            preprocessing=request.preprocessing.model_dump(mode="json") if getattr(request, "preprocessing", None) else None,
            bandpass_hz=bp,
            notch_hz=getattr(request, "notch_hz", None),
            preprocessing_identity=str(getattr(prepared, "source_identity", "") or ""),
            n_clusters=request.n_clusters,
            used_gfp_peak_count=result.used_gfp_peak_count,
            gfp_peak_count=result.gfp_peak_count,
            global_gev=result.global_gev,
            min_segment_ms=float(request.min_segment_ms),
            effective_montage_id=effective_montage_id,
            warnings=warnings,
        )
        response = MicrostatesAnalyzeResponse(
            recording_id=recording_id,
            requested_start_s=float(request.start_s),
            requested_window_s=float(request.window_s),
            actual_start_s=float(start_sample / sfreq),
            actual_end_s=float(end_sample / sfreq),
            duration_ms=result.duration_ms,
            clean_duration_s=result.clean_duration_s,
            sfreq_raw_hz=sfreq,
            sfreq_effective_hz=result.sfreq_effective_hz,
            n_clusters=request.n_clusters,
            bandpass=request.bandpass,
            min_segment_ms=float(request.min_segment_ms),
            smooth_window_ms=float(request.smooth_window_ms),
            channels=cortical_channels,
            excluded_non_cortical_channels=excluded_non_cortical,
            gfp_peak_count=result.gfp_peak_count,
            used_gfp_peak_count=result.used_gfp_peak_count,
            max_abs_uv=result.max_abs_uv,
            classes=class_summaries,
            segments=[
                MicrostateSegmentRun(state=item.state, start_ms=item.start_ms, end_ms=item.end_ms)
                for item in result.segments
            ],
            gfp_uv=list(result.gfp_uv),
            gfp_step_ms=result.gfp_step_ms,
            transition_matrix=[[float(v) for v in row] for row in result.transition_matrix],
            expected_transition_matrix=[[float(v) for v in row] for row in result.expected_transition_matrix],
            transition_matrix_with_self=[[float(v) for v in row] for row in result.transition_matrix_with_self],
            global_gev=result.global_gev,
            global_mean_duration_ms=result.global_mean_duration_ms,
            transition_frequency_hz=result.transition_frequency_hz,
            shannon_entropy_bits=result.shannon_entropy_bits,
            dominant_sequence=result.dominant_sequence,
            warnings=warnings,
            algorithm_version=MICROSTATES_ALGORITHM_VERSION,
            provenance={
                "rereference": "algorithm_average_reference_cortical" if apply_algorithm_average_reference
                else "selected_montage_reference",
                "reference_source": reference_source,
                "reference_channels": list(configured_labels or ()),
                "reference_mode": reference_mode,
                "reference_profile_id": microstates_reference_profile_id(
                    montage_catalogue, configured_labels, effective_montage_id,
                ),
                "analysis_montage_id": effective_montage_id,
                "preprocessing_montage_id": effective_montage_id,
                "microstates_montage_id": effective_montage_id,
                "display_montage_id": getattr(target_recording, "selected_montage_id", None),
                "display_montage_unchanged": True,
                "bandpass_hz": [1.0, 40.0] if request.bandpass == "1-40" else [2.0, 20.0],
                "effective_evidence": effective_ev,
                "input_digest": effective_ev["input_digest"],
                "execution_snapshot": execution_snapshot,
                "preprocessing_active": preprocessing_active,
                "entropy_definition": "empirical_conditional_entropy_bits_per_switch",
                "bad_interval_count": len(bad_intervals_rel),
                "label_semantics": MICROSTATES_LABEL_SEMANTICS,
                "label_order": "descending_cluster_gev_then_original_index",
                "polarity_convention": "largest_absolute_channel_positive",
                "mean_peak_gfp_uv": result.mean_peak_gfp_uv,
                "smoothing_factor": MICROSTATES_SMOOTHING_FACTOR if request.smooth_window_ms > 0.0 else 0,
                "smoothing_window_ms": float(request.smooth_window_ms),
                "smoothing_half_window_samples": max(
                    1,
                    int(round(request.smooth_window_ms * 0.5 * result.sfreq_effective_hz / 1000.0)),
                ),
                "min_segment_samples": max(
                    0,
                    int(round(request.min_segment_ms * result.sfreq_effective_hz / 1000.0)),
                ),
                "clustering": {
                    "method": "ModKMeans",
                    "n_init": 20,
                    "max_iter": 500,
                    "tol": 1e-6,
                    "random_state": 42,
                },
            },
        )

        self._cache.publish_response(cache_key, recording_id, generation, response, execution_context)
        return response
