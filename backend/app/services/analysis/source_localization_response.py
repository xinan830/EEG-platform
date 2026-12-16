"""Pure response builder for standard-template 3D EEG source localization."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Callable, Mapping

import mne
import numpy as np

from app.core.provenance import implementation_version
from app.models.source_localization import (
    SOLVER_EFFECTIVE_REFERENCE,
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
    SourceEstimateResult,
)
from app.services.analysis.source_localization_sampling import SampledTimeSlot
from app.services.analysis.results.topomap_3d_cortex import (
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


def build_source_localization_response(
    *,
    recording_id: str,
    request_id: str | None,
    request: SourceLocalizationRequest,
    result: SourceEstimateResult,
    summary_vec: np.ndarray,
    asset_dir: object,
    slots: list[SampledTimeSlot],
    evidence: SourceLocalizationEvidenceBundle,
    check_cancelled: Callable[[], None] = lambda: None,
) -> SourceLocalizationResponse:
    """Assemble versioned SourceLocalizationResponse with strict gap non-zero-filling."""
    if not np.all(np.isfinite(result.scores)):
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
    peak = int(np.argmax(summary_vec))
    distances = np.linalg.norm(positions - positions[peak], axis=1)
    weights = summary_vec ** 2
    dispersion = float(np.sqrt(np.sum(weights * distances ** 2) / max(float(weights.sum()), 1e-30)))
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
        low_hz=float(request.low_hz),
        high_hz=float(request.high_hz),
        notch_hz=float(request.notch_hz) if request.notch_hz is not None else None,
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
        annotated_artifact_ratio=float(evidence.annotated_artifact_ratio),
        noise_cov_source=result.noise_cov_source,
        snr=float(result.snr),
        loose=float(result.loose),
        depth=float(result.depth),
        boundary_notice=TEMPLATE_VALIDATED_NOTICE,
        asset_manifest_sha256=evidence.manifest_sha256,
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
        summary_values_f32_b64=_encode_f32_b64(summary_vec),
        peak_hemi="lh" if peak < lh_n else "rh",
        peak_vertex_index=peak if peak < lh_n else peak - lh_n,
        peak_position_mm=positions[peak].tolist(),
        peak_value=float(summary_vec[peak]),
        spatial_dispersion_mm=dispersion,
        warnings=evidence.warnings,
        provenance=provenance,
    )
