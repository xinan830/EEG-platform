"""Response DTO builder for exploratory band-limited envelope co-activation patterns."""

from __future__ import annotations

from typing import Any

from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.models.envelope_cap import (
    EnvelopeCapAnalyzeRequest,
    EnvelopeCapAnalyzeResponse,
    EnvelopeCapBinRowDto,
    EnvelopeCapSilhouetteCandidateDto,
    EnvelopeCapStabilityDto,
    EnvelopeCapStateSummaryDto,
    EnvelopeCapTopomapDto,
    EnvelopeCapTopomapPointDto,
    EnvelopeCapTransitionRowDto,
)
from app.scientific.primitives import (
    BAND_LABELS,
    BAND_RANGES_HZ,
    ENVELOPE_CAP_ALGORITHM_VERSION,
)


def build_envelope_cap_response(
    *,
    recording_id: str,
    request_id: str | None,
    implementation_version: str,
    source_identity: str,
    source_sha256: str | None = None,
    montage_name: str,
    effective_ref: str,
    electrode_geometry: dict[str, Any] | None,
    sfreq: float,
    total_samples: int,
    cortical_channels: list[str],
    excluded_non_cortical: list[str],
    request: EnvelopeCapAnalyzeRequest,
    grid: Any,
    feature_set: Any,
    clustering: Any,
    warnings: list[str],
) -> EnvelopeCapAnalyzeResponse:
    low_hz, high_hz = BAND_RANGES_HZ[request.band]
    bin_dtos = [
        EnvelopeCapBinRowDto(
            grid_index=b.grid_index,
            start_sample=b.start_sample,
            end_sample=b.end_sample,
            start_s=float(b.start_s),
            end_s=float(b.end_s),
            center_s=float(b.center_s),
            available=bool(clustering.bin_available_after_selection[idx]),
            unavailable_reason=clustering.bin_reasons_after_selection[idx],
            state_id=clustering.state_labels_per_bin[idx],
            state_label=f"CAP {clustering.state_labels_per_bin[idx]}"
            if clustering.state_labels_per_bin[idx] is not None else None,
            gfp_uv=None if b.gfp_uv is None else float(b.gfp_uv),
        )
        for idx, b in enumerate(feature_set.bins)
    ]
    valid_cnt = sum(1 for ok in clustering.bin_available_after_selection if ok)
    states_dto = [
        EnvelopeCapStateSummaryDto(
            state_id=s.state_id,
            state_label=s.state_label,
            bin_count=s.bin_count,
            occupancy=float(s.occupancy),
            run_count=s.run_count,
            occurrence_per_valid_min=float(s.occurrence_per_valid_min),
            mean_duration_s=float(s.mean_duration_s),
            mean_envelope_uv=float(s.mean_envelope_uv),
            max_envelope_uv=float(s.max_envelope_uv),
            pattern_uv=s.pattern_uv,
            pattern_z=s.pattern_z,
            topomap=EnvelopeCapTopomapDto(
                available=bool(s.topomap["available"]),
                unavailable_reason=s.topomap["unavailable_reason"],
                spatial_coverage_ratio=float(s.topomap["spatial_coverage_ratio"]),
                min_value=float(s.topomap["min_value"]),
                max_value=float(s.topomap["max_value"]),
                mean_value=float(s.topomap["mean_value"]),
                points=[EnvelopeCapTopomapPointDto(**pt) for pt in s.topomap["points"]],
                grid_width=int(s.topomap["grid_width"]),
                grid_height=int(s.topomap["grid_height"]),
                grid_values=s.topomap["grid_values"],
            ),
        )
        for s in clustering.states
    ]
    effective_ev = build_effective_evidence_v1(
        analysis_request=request,
        recording_id=recording_id,
        source_sha256=source_sha256 or source_identity,
        algorithm_id="envelope_cap",
        algorithm_version=ENVELOPE_CAP_ALGORITHM_VERSION,
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s) if request.end_s is not None else None,
        effective_start_s=float(grid.start_sample / sfreq),
        effective_end_s=float(feature_set.bins[-1].end_sample / sfreq),
        original_sfreq_hz=float(sfreq),
        effective_sfreq_hz=float(sfreq),
        effective_channels=cortical_channels,
        excluded_channels=excluded_non_cortical,
        selected_reference=str(effective_ref),
        effective_reference=str(effective_ref),
        preprocessing_identity=str(source_identity),
        band_id=str(request.band),
        low_hz=float(low_hz),
        high_hz=float(high_hz),
        unit="z_envelope",
        quality_status="valid" if valid_cnt > 0 else "invalid",
        sample_start=int(grid.start_sample),
        sample_end=int(feature_set.bins[-1].end_sample),
        effective_clean_duration_s=float(clustering.valid_duration_s),
        request_id=request_id,
    )
    execution_snapshot = build_execution_snapshot(
        effective_evidence=effective_ev,
        algorithm_label="包络共激活模式 (CAP)",
        signal_processing=extract_signal_processing(
            preprocessing=request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
            filter_low_hz=float(request.low_hz),
            filter_high_hz=float(request.high_hz),
            notch_hz=None if request.notch_hz is None else float(request.notch_hz),
            filter_phase="zero_phase",
            preprocessing_identity=str(source_identity),
        ),
        algorithm_params=[
            SnapshotParamItem("band", "包络频段", f"{BAND_LABELS[request.band]} ({low_hz:g}–{high_hz:g} Hz)"),
            SnapshotParamItem("bin_ms", "时间分箱", f"{float(request.envelope_bin_ms):g} ms"),
            SnapshotParamItem("frame_selection", "帧筛选", str(request.frame_selection_mode)),
            SnapshotParamItem("state_count", "聚类数 K", str(request.state_count)),
            SnapshotParamItem("bins", "有效分箱", f"{valid_cnt}/{len(feature_set.bins)}"),
        ],
        input_unit="z_envelope",
        scope_kind="interval",
        explicit_coverage_ratio=float(clustering.coverage_ratio),
        selected_montage_id=request.montage_id,
        warnings=warnings,
    )
    return EnvelopeCapAnalyzeResponse(
        recording_id=recording_id,
        algorithm_version=ENVELOPE_CAP_ALGORITHM_VERSION,
        implementation_version=implementation_version,
        band=request.band,
        band_label=BAND_LABELS[request.band],
        band_range_hz=[low_hz, high_hz],
        sfreq_hz=float(sfreq),
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s) if request.end_s is not None else float(total_samples / sfreq),
        actual_start_s=float(grid.start_sample / sfreq),
        actual_end_s=float(feature_set.bins[-1].end_sample / sfreq),
        envelope_bin_ms=float(request.envelope_bin_ms),
        effective_bin_s=float(grid.effective_bin_s),
        bin_samples=grid.bin_samples,
        edge_trim_samples=feature_set.edge_trim_samples,
        edge_trim_s=float(feature_set.edge_trim_s),
        standardize_mode=request.standardize_mode,
        frame_selection_mode=request.frame_selection_mode,
        gfp_quantile=float(request.gfp_quantile) if request.frame_selection_mode == "gfp_quantile" else None,
        gfp_threshold_uv=clustering.gfp_threshold_uv,
        state_count=request.state_count,
        excluded_constant_channel_count=clustering.excluded_constant_channel_count,
        random_seed=request.random_seed,
        repeat_count=request.repeat_count,
        channels=cortical_channels,
        excluded_non_cortical_channels=excluded_non_cortical,
        total_bin_count=len(feature_set.bins),
        valid_bin_count=valid_cnt,
        unavailable_bin_count=len(feature_set.bins) - valid_cnt,
        valid_duration_s=float(clustering.valid_duration_s),
        coverage_ratio=float(clustering.coverage_ratio),
        topomap_available=bool(clustering.topomap_available),
        topomap_unavailable_reason=clustering.topomap_unavailable_reason,
        states=states_dto,
        bins=bin_dtos,
        transition_matrix=[
            EnvelopeCapTransitionRowDto(
                from_state_id=t.from_state_id,
                from_state_label=t.from_state_label,
                outgoing_count=t.outgoing_count,
                probabilities=t.probabilities,
                unavailable_reason=t.unavailable_reason,
            )
            for t in clustering.transitions
        ],
        silhouette_candidates=[
            EnvelopeCapSilhouetteCandidateDto(**c) for c in clustering.silhouette_candidates
        ],
        stability=EnvelopeCapStabilityDto(
            repeat_count=request.repeat_count,
            seeds=clustering.stability_seeds,
            ari_values=clustering.ari_values,
            mean_ari=clustering.mean_ari,
            min_ari=clustering.min_ari,
        ),
        warnings=warnings,
        provenance={
            "recording_id": recording_id,
            "request_id": request_id,
            "source_identity": source_identity,
            "sfreq_hz": float(sfreq),
            "start_sample": grid.start_sample,
            "end_sample": grid.end_sample,
            "bin_samples": grid.bin_samples,
            "edge_trim_samples": feature_set.edge_trim_samples,
            "edge_trim_s": float(feature_set.edge_trim_s),
            "channel_order": cortical_channels,
            "excluded_non_cortical_channels": excluded_non_cortical,
            "montage_id": request.montage_id,
            "montage_name": montage_name,
            "effective_reference": effective_ref,
            "effective_evidence": effective_ev,
            "input_digest": effective_ev["input_digest"],
            "execution_snapshot": execution_snapshot,
            "electrode_geometry": electrode_geometry,
            "topomap_coordinate_source": "recording_geometry" if electrode_geometry else "standard_montage",
            "topomap_standard_montage": None if electrode_geometry else STANDARD_MONTAGE_NAME,
            "filter": {
                "low_hz": request.low_hz,
                "high_hz": request.high_hz,
                "notch_hz": request.notch_hz,
                "scope": "contiguous_clean_segments",
            },
            "preprocessing": request.preprocessing.model_dump(mode="json"),
            "quality_policy": "contiguous_clean_hilbert_edge_trimmed_no_gap_bridging",
            "clustering": {
                "algorithm": "kmeans_euclidean",
                "state_count": request.state_count,
                "n_init": 10,
                "max_iter": 300,
                "standardize_mode": request.standardize_mode,
                "frame_selection_mode": request.frame_selection_mode,
                "gfp_quantile": request.gfp_quantile if request.frame_selection_mode == "gfp_quantile" else None,
                "channel_scaling": clustering.channel_scaling,
                "random_seed": request.random_seed,
                "repeat_count": request.repeat_count,
                "state_order": "occupancy_desc_mean_uv_asc_centroid_lexicographic_first_member",
            },
            "algorithm_version": ENVELOPE_CAP_ALGORITHM_VERSION,
            "implementation_version": implementation_version,
            "exploratory_notice": "exploratory_band_limited_envelope_cap_not_clinical_or_literature_validated",
        },
    )
