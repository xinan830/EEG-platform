"""Pure response builder for standard-template 3D EEG source localization."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Callable, Mapping

import mne
import numpy as np

from app.core.provenance import implementation_version
from app.scientific.contracts.execution_snapshot import (
    SnapshotParamItem,
    solver_rereferenced_scope,
)
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.models.source_localization import (
    SOLVER_EFFECTIVE_REFERENCE,
    SourceLobeRms,
    SourceLocalizationFrameDto,
    SourceLocalizationProvenanceDto,
    SourceLocalizationRequest,
    SourceLocalizationResponse,
)
from app.scientific.primitives import (
    DISPLAY_FSAVERAGE_MODEL_ID,
    DISPLAY_VERTEX_MAPPING_ID,
    SOURCE_LOCALIZATION_ALGORITHM_VERSION,
    SOURCE_LOCALIZATION_GATE_VERSION,
    SOURCE_LOCALIZATION_UNIT,
    SOURCE_MODEL_ID,
    TEMPLATE_VALIDATED_NOTICE,
    source_lobe_rms,
    SourceEstimateResult,
)
from app.services.analysis.source_localization_sampling import SampledTimeSlot
from app.services.analysis.source_localization_solver_execution import SourceWindowSummary
from app.scientific.contracts.source_display import (
    FSAVERAGE_DISPLAY_MAPPING_ID,
    FSAVERAGE_DISPLAY_MODEL_ID,
    FSAVERAGE_DISPLAY_MODEL_VERSION,
    FSAVERAGE_DISPLAY_NPZ_SHA256,
)


@dataclass(frozen=True)
class SourceLocalizationEvidenceBundle:
    """Validated preprocessing, reference, and timing metadata for provenance."""

    verified_reference: str
    montage_snapshot_sha256: str | None
    channel_label_map: Mapping[str, str]
    excluded_channels: list[str]
    effective_start_s: float
    effective_end_s: float
    frequency_band_id: str
    frequency_band_label: str
    effective_clean_duration_s: float
    edge_trim_s: float
    bad_channel_policy: str
    artifact_rejection_policy: str
    artifact_removal_requested: str
    artifact_removal_method: str
    artifact_removal_applied: bool
    artifact_removal_reason: str | None
    ica_applied: bool
    ica_review_model_fingerprint: str | None
    ica_decision_digest: str | None
    preprocessing_identity: str
    source_recording_sha256: str | None
    original_sfreq_hz: float
    effective_sfreq_hz: float
    resampling_applied: bool
    clean_sample_ratio: float
    effective_sample_ratio: float
    annotated_artifact_ratio: float
    model_version: str
    manifest_sha256: str
    warnings: list[str]


def _encode_f32_b64(values: np.ndarray) -> str:
    arr = np.ascontiguousarray(values, dtype="<f4")
    if not np.all(np.isfinite(arr)):
        raise ValueError("Source estimate contains non-finite float32 values.")
    return base64.b64encode(arr.tobytes()).decode("ascii")


def _preprocessing_strategy(request: SourceLocalizationRequest, evidence: SourceLocalizationEvidenceBundle) -> str:
    """Name the processing steps actually used; parameter values remain separate provenance fields."""
    steps = ["bandpass"]
    if request.notch_hz is not None:
        steps.append("notch")
    if evidence.bad_channel_policy != "none":
        steps.append(f"bad_channel_{evidence.bad_channel_policy}")
    if evidence.artifact_rejection_policy != "none":
        steps.append(f"artifact_rejection_{evidence.artifact_rejection_policy}")
    if evidence.artifact_removal_applied:
        steps.append(f"artifact_removal_{evidence.artifact_removal_method}")
    if evidence.resampling_applied:
        steps.append("resample_poly")
    return "+".join(steps)


def _summarize_cortical_map(
    vec: np.ndarray,
    positions: np.ndarray,
    lh_n: int,
) -> tuple[str, str, int, list[float], float, float]:
    peak = int(np.argmax(vec))
    distances = np.linalg.norm(positions - positions[peak], axis=1)
    weights = vec ** 2
    dispersion = float(np.sqrt(np.sum(weights * distances ** 2) / max(float(weights.sum()), 1e-30)))
    peak_hemi = "lh" if peak < lh_n else "rh"
    peak_vert = peak if peak < lh_n else peak - lh_n
    return (
        _encode_f32_b64(vec),
        peak_hemi,
        peak_vert,
        positions[peak].tolist(),
        float(vec[peak]),
        dispersion,
    )


def build_source_localization_response(
    *,
    recording_id: str,
    request_id: str | None,
    request: SourceLocalizationRequest,
    result: SourceEstimateResult,
    window_summary: SourceWindowSummary,
    asset_dir: object,
    slots: list[SampledTimeSlot],
    evidence: SourceLocalizationEvidenceBundle,
    check_cancelled: Callable[[], None] = lambda: None,
) -> SourceLocalizationResponse:
    """Assemble versioned SourceLocalizationResponse with strict gap non-zero-filling."""
    if result.scores.size > 0 and not np.all(np.isfinite(result.scores)):
        raise ValueError("Source estimate scores contain non-finite values.")

    lh_n = int(result.lh_vertex_count)
    frames: list[SourceLocalizationFrameDto] = []
    valid_vectors: list[np.ndarray] = []
    for slot in slots:
        check_cancelled()
        if not slot.available or slot.valid_row_index is None:
            frames.append(
                SourceLocalizationFrameDto(
                    time_s=round(float(slot.time_s), 6),
                    actual_time_s=None,
                    sample_index=int(slot.sample_index),
                    available=False,
                    reason=slot.reason or "REJECTED_OR_NON_FINITE_GAP",
                    peak_hemi=None,
                    peak_vertex_index=None,
                    peak_position_mm=None,
                    peak_value=None,
                    values_f32_b64=None,
                )
            )
            continue

        col = np.asarray(result.scores[:, slot.valid_row_index], dtype=np.float64)
        valid_vectors.append(col)
        peak_global = int(np.argmax(col))
        peak_hemi = "lh" if peak_global < lh_n else "rh"
        peak_hemi_idx = peak_global if peak_global < lh_n else peak_global - lh_n
        frame_pos_mm = (
            [float(v) for v in result.frame_peak_positions_mm[slot.valid_row_index]]
            if slot.valid_row_index < len(result.frame_peak_positions_mm)
            else None
        )
        frames.append(
            SourceLocalizationFrameDto(
                time_s=round(float(slot.time_s), 6),
                actual_time_s=round(float(slot.actual_time_s), 6) if slot.actual_time_s is not None else None,
                sample_index=int(slot.sample_index),
                available=True,
                reason=None,
                peak_hemi=peak_hemi,
                peak_vertex_index=peak_hemi_idx,
                peak_position_mm=frame_pos_mm,
                peak_value=float(col[peak_global]),
                values_f32_b64=_encode_f32_b64(col),
            )
        )

    check_cancelled()
    from pathlib import Path
    base = Path(asset_dir) if asset_dir is not None else Path(__file__).resolve().parents[2] / "assets" / "source_model"
    src = mne.read_source_spaces(str(base / "fsaverage-src.fif"), verbose="ERROR")
    positions = np.vstack([src[0]["rr"][src[0]["vertno"]], src[1]["rr"][src[1]["vertno"]]]) * 1000.0
    warnings = list(evidence.warnings)
    try:
        rows = source_lobe_rms(src, window_summary.rms_scores, result.display_surface_sha256)
        lobes = [SourceLobeRms(lobe=name, left=l, right=r, li_percent=li) for name, l, r, li in rows]
    except (ValueError, OSError, KeyError, IndexError, ZeroDivisionError):
        lobes = None
        warnings.append("DK 脑叶统计不可用：请检查模板图谱和求解网格。")
    rms_stats = _summarize_cortical_map(window_summary.rms_scores, positions, lh_n)
    mean_stats = _summarize_cortical_map(window_summary.mean_scores, positions, lh_n)
    active_stats = rms_stats if request.summary_mode == "rms" else mean_stats
    summary_unit = (
        "sLORETA RMS (dimensionless standardized score)"
        if request.summary_mode == "rms"
        else "sLORETA mean amplitude (dimensionless standardized score)"
    )
    effective_ev = build_effective_evidence_v1(
        analysis_request=request,
        recording_id=recording_id,
        source_sha256=evidence.source_recording_sha256,
        algorithm_id="source_localization",
        algorithm_version=SOURCE_LOCALIZATION_ALGORITHM_VERSION,
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s),
        effective_start_s=float(evidence.effective_start_s),
        effective_end_s=float(evidence.effective_end_s),
        original_sfreq_hz=float(evidence.original_sfreq_hz),
        effective_sfreq_hz=float(evidence.effective_sfreq_hz),
        effective_channels=list(result.canonical_channels),
        excluded_channels=evidence.excluded_channels,
        selected_reference=evidence.verified_reference,
        effective_reference="average_reference_projection",
        preprocessing_identity=evidence.preprocessing_identity,
        band_id=evidence.frequency_band_id,
        low_hz=float(request.low_hz),
        high_hz=float(request.high_hz),
        unit=summary_unit,
        quality_status="valid",
        effective_clean_duration_s=float(evidence.effective_clean_duration_s),
        effective_sample_count=int(window_summary.sample_count),
        request_id=request_id,
        extra={"snr": float(result.snr), "model_version": evidence.model_version, "manifest_sha256": evidence.manifest_sha256},
    )
    execution_snapshot = build_execution_snapshot(
        effective_evidence=effective_ev,
        algorithm_label="3D 源定位 (模板)",
        signal_processing=extract_signal_processing(
            filter_low_hz=float(request.low_hz),
            filter_high_hz=float(request.high_hz),
            notch_hz=float(request.notch_hz) if request.notch_hz is not None else None,
            filter_phase="zero_phase",
            preprocessing_identity=evidence.preprocessing_identity,
            bad_channel_policy_override=evidence.bad_channel_policy,
            bad_channels_override=tuple(request.preprocessing.bad_channels.channels),
            artifact_rejection_policy_override=evidence.artifact_rejection_policy,
            artifact_removal_method_override=evidence.artifact_removal_method,
            artifact_removal_applied_override=bool(evidence.artifact_removal_applied),
            artifact_removal_reason_override=evidence.artifact_removal_reason,
            ica_excluded_override=tuple(request.preprocessing.artifact_removal.ica_exclude_components or ()) if evidence.ica_applied else (),
            ica_confirmed_override=bool(evidence.ica_applied) if evidence.artifact_removal_method == "ica_infomax" else None,
            ica_fingerprint_override=evidence.ica_review_model_fingerprint,
        ),
        algorithm_params=[
            SnapshotParamItem("head_model", "标准头模", f"{SOURCE_MODEL_ID} ({evidence.model_version})"),
            SnapshotParamItem("method", "逆解方法", str(result.method)),
            SnapshotParamItem("band", "分析频段", f"{evidence.frequency_band_label}"),
            SnapshotParamItem("summary_mode", "汇总方式", "RMS" if request.summary_mode == "rms" else "Mean"),
            SnapshotParamItem("snr", "信噪比 SNR", f"{float(result.snr):g}"),
            SnapshotParamItem("edge_trim_s", "边缘裁剪", f"{float(evidence.edge_trim_s):.3f} s"),
            SnapshotParamItem("vertices", "皮层顶点数", f"{lh_n + int(result.rh_vertex_count)}"),
        ],
        pipeline_kind="solver_rereferenced",
        dependency_scope=solver_rereferenced_scope(solver_reference_label="19 导平均参考投影 (CAR)"),
        input_unit=summary_unit,
        scope_kind="window",
        explicit_coverage_ratio=float(evidence.effective_sample_ratio),
        selected_montage_id=request.montage_id,
        warnings=evidence.warnings,
    )
    provenance = SourceLocalizationProvenanceDto(
        algorithm_version=SOURCE_LOCALIZATION_ALGORITHM_VERSION,
        model_id=SOURCE_MODEL_ID,
        model_version=evidence.model_version,
        gate_version=SOURCE_LOCALIZATION_GATE_VERSION,
        mne_version=mne.__version__,
        method=result.method,
        unit=SOURCE_LOCALIZATION_UNIT,
        surface_id=DISPLAY_FSAVERAGE_MODEL_ID,
        vertex_mapping_id=DISPLAY_VERTEX_MAPPING_ID,
        display_surface_sha256=result.display_surface_sha256,
        display_mesh_id=FSAVERAGE_DISPLAY_MODEL_ID,
        display_mesh_version=FSAVERAGE_DISPLAY_MODEL_VERSION,
        display_mapping_id=FSAVERAGE_DISPLAY_MAPPING_ID,
        display_mapping_asset_sha256=FSAVERAGE_DISPLAY_NPZ_SHA256,
        coordinate_frame=result.coordinate_frame,
        lh_vertex_count=lh_n,
        rh_vertex_count=int(result.rh_vertex_count),
        selected_montage_id=request.montage_id,
        montage_snapshot_sha256=evidence.montage_snapshot_sha256,
        selected_recording_reference=evidence.verified_reference,
        requested_recording_reference=request.selected_reference,
        effective_solver_reference=SOLVER_EFFECTIVE_REFERENCE,
        effective_channels=list(result.canonical_channels),
        channel_label_map=dict(evidence.channel_label_map),
        excluded_channels=list(evidence.excluded_channels),
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s),
        effective_start_s=float(evidence.effective_start_s),
        effective_end_s=float(evidence.effective_end_s),
        frequency_band_id=evidence.frequency_band_id,  # type: ignore[arg-type]
        frequency_band_label=evidence.frequency_band_label,
        low_hz=float(request.low_hz),
        high_hz=float(request.high_hz),
        notch_hz=float(request.notch_hz) if request.notch_hz is not None else None,
        summary_mode=request.summary_mode,
        summary_unit=summary_unit,
        effective_clean_duration_s=round(float(evidence.effective_clean_duration_s), 4),
        summary_sample_count=int(window_summary.sample_count),
        edge_trim_s=float(evidence.edge_trim_s),
        bad_channel_policy=evidence.bad_channel_policy,
        artifact_rejection_policy=evidence.artifact_rejection_policy,
        preprocessing_strategy=_preprocessing_strategy(request, evidence),
        artifact_removal_requested=evidence.artifact_removal_requested,
        artifact_removal_method=evidence.artifact_removal_method,
        artifact_removal_applied=bool(evidence.artifact_removal_applied),
        artifact_removal_reason=evidence.artifact_removal_reason,
        ica_applied=bool(evidence.ica_applied),
        ica_review_model_fingerprint=evidence.ica_review_model_fingerprint,
        ica_decision_digest=evidence.ica_decision_digest,
        preprocessing_identity=evidence.preprocessing_identity,
        source_recording_sha256=evidence.source_recording_sha256,
        backend_implementation_version=implementation_version(),
        original_sfreq_hz=float(evidence.original_sfreq_hz),
        effective_sfreq_hz=float(evidence.effective_sfreq_hz),
        resampling_applied=bool(evidence.resampling_applied),
        clean_sample_ratio=float(evidence.clean_sample_ratio),
        effective_sample_ratio=float(evidence.effective_sample_ratio),
        annotated_artifact_ratio=float(evidence.annotated_artifact_ratio),
        noise_cov_source=result.noise_cov_source,
        snr=float(result.snr),
        loose=float(result.loose),
        depth=float(result.depth),
        boundary_notice=TEMPLATE_VALIDATED_NOTICE,
        asset_manifest_sha256=evidence.manifest_sha256,
        input_digest=effective_ev["input_digest"],
        effective_evidence=effective_ev,
        execution_snapshot=execution_snapshot,
    )

    return SourceLocalizationResponse(
        recording_id=recording_id,
        request_id=request_id,
        available=True,
        code="SOURCE_LOCALIZATION_OK",
        message="标准模板 sLORETA 源定位估计完成（有效点已应用平均参考投影）。",
        boundary_notice=TEMPLATE_VALIDATED_NOTICE,
        start_s=float(request.start_s),
        end_s=float(request.end_s),
        frames=frames,
        summary_mode=request.summary_mode,
        summary_values_f32_b64=active_stats[0],
        peak_hemi=active_stats[1],  # type: ignore[arg-type]
        peak_vertex_index=active_stats[2],
        peak_position_mm=active_stats[3],
        peak_value=active_stats[4],
        spatial_dispersion_mm=active_stats[5],
        summary_rms_values_f32_b64=rms_stats[0],
        summary_mean_values_f32_b64=mean_stats[0],
        rms_peak_hemi=rms_stats[1],  # type: ignore[arg-type]
        rms_peak_vertex_index=rms_stats[2],
        rms_peak_position_mm=rms_stats[3],
        rms_peak_value=rms_stats[4],
        rms_spatial_dispersion_mm=rms_stats[5],
        mean_peak_hemi=mean_stats[1],  # type: ignore[arg-type]
        mean_peak_vertex_index=mean_stats[2],
        mean_peak_position_mm=mean_stats[3],
        mean_peak_value=mean_stats[4],
        mean_spatial_dispersion_mm=mean_stats[5],
        warnings=warnings,
        dk_lobe_area_rms=lobes,
        provenance=provenance,
    )
