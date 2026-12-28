"""Build the solver input on the original sample clock, preserving rejected gaps."""

from dataclasses import dataclass
from typing import Callable

import numpy as np

from app.models.individual_source import IndividualSourceRequest
from app.models.source_localization import SourceLocalizationRequest
from app.scientific.primitives import SourceLocalizationUnavailableError
from app.services.preprocessing.analysis_preprocess_cache import PreprocessedRecording
from app.scientific.contracts.source_bands import BandQualityPolicy, ResolvedFrequencyBand, resolve_frequency_band
from app.scientific.primitives import build_padded_valid_mask, build_window_artifact_mask, compute_band_quality_policy
from .source_localization_sampling import SampledSourceWindow, compute_resampling_ratio, validate_and_slice_window

MIN_CLEAN_SAMPLE_RATIO = 0.20


@dataclass(frozen=True)
class SourceWindow:
    sampled: SampledSourceWindow
    band: ResolvedFrequencyBand
    policy: BandQualityPolicy
    original_hz: float
    effective_hz: float
    resampled: bool
    start_s: float
    end_s: float
    effective_clean_duration_s: float
    clean_ratio: float
    effective_sample_ratio: float
    annotated_ratio: float


def prepare_source_window(
    prepared: PreprocessedRecording, request: SourceLocalizationRequest | IndividualSourceRequest,
    kept_indices: list[int], kept_names: list[str], *, reject: bool,
    check_cancelled: Callable[[], None], sample_runs: Callable[..., SampledSourceWindow],
) -> SourceWindow:
    orig_sfreq = float(prepared.sfreq)
    total_samples = int(prepared.data.shape[0])
    start_sample, end_sample, actual_start_s, actual_end_s = validate_and_slice_window(
        total_samples, orig_sfreq, request.start_s, request.end_s
    )
    up, down, effective_sfreq, resampling_applied = compute_resampling_ratio(
        orig_sfreq, request.target_sfreq_hz, request.high_hz
    )

    sub_data = np.asarray(prepared.data[start_sample:end_sample, kept_indices], dtype=np.float64)
    finite_mask = np.all(np.isfinite(sub_data), axis=1)
    artifact_intervals = getattr(prepared, "artifact_intervals", ()) or ()
    annotated_mask = build_window_artifact_mask(
        artifact_intervals, kept_names, start_sample, len(sub_data)
    )
    annotated_ratio = float(np.mean(annotated_mask)) if len(annotated_mask) > 0 else 0.0
    valid_mask = finite_mask & (~annotated_mask if reject else True)
    clean_ratio = float(np.mean(valid_mask)) if len(valid_mask) > 0 else 0.0
    if clean_ratio < MIN_CLEAN_SAMPLE_RATIO or not np.any(valid_mask):
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
            f"有效清洁样本比例不足（{clean_ratio * 100:.1f}% < 20.0%），无法生成可信源定位估计。",
        )

    band = resolve_frequency_band(request.frequency_band, request.low_hz, request.high_hz)
    policy = compute_band_quality_policy(band, request.notch_hz)
    padded_valid_mask, pad_start, _ = build_padded_valid_mask(
        prepared.data, kept_indices, artifact_intervals, kept_names,
        reject, start_sample, end_sample, total_samples,
        orig_sfreq=orig_sfreq, edge_trim_s=policy.edge_trim_s,
        min_clean_run_s=policy.min_clean_run_s,
    )
    sampled_window = sample_runs(
        sub_data, valid_mask, start_sample=start_sample, end_sample=end_sample,
        orig_sfreq=orig_sfreq, actual_start_s=actual_start_s, actual_end_s=actual_end_s,
        max_time_points=request.max_time_points, up=up, down=down,
        resampling_applied=resampling_applied, edge_trim_s=policy.edge_trim_s,
        min_clean_run_s=policy.min_clean_run_s, padded_valid_mask=padded_valid_mask,
        pad_start=pad_start, total_samples=total_samples, check_cancelled=check_cancelled,
    )
    effective_clean_duration_s = float(sampled_window.effective_clean_samples_orig) / orig_sfreq
    effective_sample_ratio = (
        float(sampled_window.effective_clean_samples_orig) / float(len(sub_data))
        if len(sub_data) > 0
        else 0.0
    )
    if not sampled_window.clean_runs or effective_sample_ratio < MIN_CLEAN_SAMPLE_RATIO:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
            f"{band.band_label} 边缘保护与碎片剔除后最终有效样本比例不足"
            f"（{effective_sample_ratio * 100:.1f}% < 20.0%，原始清洁比例 {clean_ratio * 100:.1f}%），无法生成可信源定位估计。",
        )
    if effective_clean_duration_s < policy.min_effective_clean_duration_s:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
            f"{band.band_label} 有效干净时长不足（{effective_clean_duration_s:.1f} s < "
            f"{policy.min_effective_clean_duration_s:.1f} s），请增大时间窗或检查坏段设置。",
        )
    return SourceWindow(
        sampled_window, band, policy, orig_sfreq, effective_sfreq, resampling_applied,
        actual_start_s, actual_end_s, effective_clean_duration_s, clean_ratio,
        effective_sample_ratio, annotated_ratio,
    )
