"""Response DTO builder for dynamic functional connectivity states."""

from __future__ import annotations

from typing import Any

from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.models.dynamic_connectivity import (
    DynamicConnectivitySilhouetteCandidateDto,
    DynamicConnectivityStabilityDto,
    DynamicConnectivityStateSummaryDto,
    DynamicConnectivityStatesRequest,
    DynamicConnectivityStatesResponse,
    DynamicConnectivityTransitionRowDto,
    DynamicConnectivityWindowRowDto,
)
from app.scientific.primitives import (
    BAND_LABELS,
    BAND_RANGES_HZ,
    DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
    METRIC_LABELS,
)


def build_dynamic_connectivity_response(
    *,
    recording_id: str,
    request_id: str | None,
    implementation_version: str,
    source_identity: str,
    source_sha256: str | None = None,
    montage_name: str,
    effective_ref: str,
    sfreq: float,
    total_samples: int,
    cortical_channels: list[str],
    excluded_non_cortical: list[str],
    request: DynamicConnectivityStatesRequest,
    grid: Any,
    records: list[Any],
    clustering: Any,
    warnings: list[str],
) -> DynamicConnectivityStatesResponse:
    low_hz, high_hz = BAND_RANGES_HZ[request.band]
    import math
    epoch_n = math.ceil(max(2.0, 5.0 / low_hz) * sfreq)
    support = grid.window_samples // epoch_n * epoch_n
    if support != grid.window_samples:
        warnings.append(f"每窗仅前 {support / sfreq:g} 秒参与连接计算，尾部不足一个完整分段。")
    window_dtos = [
        DynamicConnectivityWindowRowDto(
            grid_index=rec.grid_index,
            start_sample=rec.start_sample,
            end_sample=rec.end_sample,
            start_s=float(rec.start_s),
            end_s=float(rec.end_s),
            center_s=(rec.start_sample + support / 2) / sfreq,
            available=rec.available,
            unavailable_reason=rec.unavailable_reason,
            state_id=clustering.state_labels_per_grid[idx],
            state_label=f"State {clustering.state_labels_per_grid[idx]}"
            if clustering.state_labels_per_grid[idx] is not None else None,
            mean_strength=None if rec.mean_strength is None else float(rec.mean_strength),
            clean_epoch_count=rec.clean_epoch_count,
            epoch_count=rec.epoch_count,
        )
        for idx, rec in enumerate(records)
    ]
    valid_cnt = sum(1 for r in records if r.available)
    # State time uses the step. For sample coverage, count overlapping supports once.
    coverage_end = records[-1].start_sample + support
    clean_samples = 0
    last_stop = grid.start_sample
    for record in records:
        if record.available:
            stop = record.start_sample + support
            clean_samples += stop - max(last_stop, record.start_sample)
            last_stop = stop
    effective_ev = build_effective_evidence_v1(
        analysis_request=request,
        recording_id=recording_id,
        source_sha256=source_sha256 or source_identity,
        algorithm_id="dynamic_connectivity",
        algorithm_version=DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s) if request.end_s is not None else None,
        effective_start_s=float(grid.start_sample / sfreq),
        effective_end_s=float(coverage_end / sfreq),
        original_sfreq_hz=float(sfreq),
        effective_sfreq_hz=float(sfreq),
        effective_channels=cortical_channels,
        excluded_channels=excluded_non_cortical,
        selected_reference=str(effective_ref),
        effective_reference=str(effective_ref),
        preprocessing_identity=str(source_identity),
        band_id=str(request.band),
        low_hz=float(BAND_RANGES_HZ[request.band][0]),
        high_hz=float(BAND_RANGES_HZ[request.band][1]),
        unit=str(request.metric),
        quality_status="valid" if valid_cnt > 0 else "invalid",
        sample_start=int(grid.start_sample),
        sample_end=int(coverage_end),
        effective_clean_duration_s=clean_samples / sfreq,
        request_id=request_id,
    )
    execution_snapshot = build_execution_snapshot(
        effective_evidence=effective_ev,
        algorithm_label="动态连接状态",
        signal_processing=extract_signal_processing(
            preprocessing=request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
            filter_low_hz=float(request.low_hz),
            filter_high_hz=float(request.high_hz),
            notch_hz=None if request.notch_hz is None else float(request.notch_hz),
            filter_phase="zero_phase",
            preprocessing_identity=str(source_identity),
        ),
        algorithm_params=[
            SnapshotParamItem("metric", "连接方法", str(METRIC_LABELS[request.metric])),
            SnapshotParamItem("band", "目标频段", f"{BAND_LABELS[request.band]} ({low_hz:g}–{high_hz:g} Hz)"),
            SnapshotParamItem("window_s", "滑窗长度", f"{float(grid.effective_window_s):g} s"),
            SnapshotParamItem("step_s", "滑窗步长", f"{float(grid.effective_step_s):g} s"),
            SnapshotParamItem("state_count", "状态数 K", str(request.state_count)),
            SnapshotParamItem("windows", "有效滑窗", f"{valid_cnt}/{len(records)}"),
        ],
        input_unit=str(request.metric),
        scope_kind="interval",
        explicit_coverage_ratio=float(clustering.coverage_ratio),
        selected_montage_id=request.montage_id,
        warnings=warnings,
    )
    return DynamicConnectivityStatesResponse(
        recording_id=recording_id,
        algorithm_version=DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
        implementation_version=implementation_version,
        metric=request.metric,
        metric_label=METRIC_LABELS[request.metric],
        band=request.band,
        band_label=BAND_LABELS[request.band],
        band_range_hz=[low_hz, high_hz],
        sfreq_hz=sfreq,
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s) if request.end_s is not None else float(total_samples / sfreq),
        actual_start_s=float(grid.start_sample / sfreq),
        actual_end_s=float(coverage_end / sfreq),
        window_s=float(request.window_s),
        step_s=float(request.step_s),
        effective_window_s=float(grid.effective_window_s),
        effective_step_s=float(grid.effective_step_s),
        window_samples=grid.window_samples,
        step_samples=grid.step_samples,
        state_count=request.state_count,
        standardize_edges=request.standardize_edges,
        excluded_constant_edge_count=clustering.excluded_constant_edge_count,
        random_seed=request.random_seed,
        repeat_count=request.repeat_count,
        channels=cortical_channels,
        excluded_non_cortical_channels=excluded_non_cortical,
        total_window_count=len(records),
        valid_window_count=valid_cnt,
        unavailable_window_count=len(records) - valid_cnt,
        valid_duration_s=float(clustering.valid_duration_s),
        coverage_ratio=float(clustering.coverage_ratio),
        states=[
            DynamicConnectivityStateSummaryDto(
                state_id=s.state_id,
                state_label=s.state_label,
                window_count=s.window_count,
                occupancy=float(s.occupancy),
                run_count=s.run_count,
                occurrence_per_valid_min=float(s.occurrence_per_valid_min),
                mean_duration_s=float(s.mean_duration_s),
                mean_strength=float(s.mean_strength),
                max_strength=float(s.max_strength),
                mean_matrix=s.mean_matrix,
            )
            for s in clustering.states
        ],
        windows=window_dtos,
        transition_matrix=[
            DynamicConnectivityTransitionRowDto(
                from_state_id=t.from_state_id,
                from_state_label=t.from_state_label,
                outgoing_count=t.outgoing_count,
                probabilities=t.probabilities,
                unavailable_reason=t.unavailable_reason,
            )
            for t in clustering.transitions
        ],
        silhouette_candidates=[
            DynamicConnectivitySilhouetteCandidateDto(**c) for c in clustering.silhouette_candidates
        ],
        stability=DynamicConnectivityStabilityDto(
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
            "sfreq_hz": sfreq,
            "start_sample": grid.start_sample,
            "end_sample": grid.end_sample,
            "window_samples": grid.window_samples,
            "analyzed_samples_per_window": support,
            "edge_transform": "clip_band_mean_to_unit_interval",
            "step_samples": grid.step_samples,
            "channel_order": cortical_channels,
            "excluded_non_cortical_channels": excluded_non_cortical,
            "montage_id": request.montage_id,
            "montage_name": montage_name,
            "effective_reference": effective_ref,
            "effective_evidence": effective_ev,
            "input_digest": effective_ev["input_digest"],
            "execution_snapshot": execution_snapshot,
            "filter": {
                "low_hz": request.low_hz,
                "high_hz": request.high_hz,
                "notch_hz": request.notch_hz,
                "scope": "contiguous_clean_segments",
            },
            "preprocessing": request.preprocessing.model_dump(mode="json"),
            "quality_policy": {
                "artifact_policy": request.preprocessing.artifact_rejection.policy,
                "reject_policy_enabled": request.preprocessing.artifact_rejection.policy == "reject",
                "rejected_intervals": "unavailable_window_no_gap_bridging",
                "finite_samples": "required",
                "minimum_clean_epochs": 5,
                "primitive_peak_amplitude_limit_uv": None,
            },
            "frequency_reduction": "arithmetic_mean_of_frequency_bin_estimates",
            "clustering": {
                "algorithm": "kmeans_euclidean",
                "state_count": request.state_count,
                "n_init": 10,
                "max_iter": 300,
                "standardize_edges": request.standardize_edges,
                "edge_scaling": clustering.edge_scaling,
                "random_seed": request.random_seed,
                "repeat_count": request.repeat_count,
            },
            "algorithm_version": DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
            "implementation_version": implementation_version,
        },
    )
