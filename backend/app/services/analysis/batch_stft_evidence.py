"""Evidence and failure payload builders for batched bounded-context STFT."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import AlgorithmFailure, AlgorithmInputs
from app.scientific.contracts.spectrogram import SPECTROGRAM_VERSION, STFT_PREPROCESSING_VERSION
from app.scientific.contracts.types import TransformPaddingEvidence
from app.scientific.primitives import _spectral_evidence

_PAD_EV = TransformPaddingEvidence().as_dict()
_PAD_OBJ = TransformPaddingEvidence()


@dataclass(frozen=True)
class BatchStftWindowResult:
    index: int
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    state: str
    quality: str
    failure: AlgorithmFailure | None
    evidence: dict[str, Any]
    provenance: dict[str, Any]
    power_linear: np.ndarray | None
    power_db: np.ndarray | None


def can_use_batch_stft(inputs: AlgorithmInputs, config: Any, window_count: int) -> bool:
    if window_count < 2:
        return False
    ctx = inputs.payload
    required = ("_recordings", "_recording", "_offline_preprocessing", "_spectral_analysis")
    if not all(hasattr(ctx, name) for name in required):
        return False
    if "load_spectrogram" in getattr(ctx, "__dict__", {}):
        return False
    if "load_spectrogram" in getattr(getattr(ctx, "_spectral_analysis", None), "__dict__", {}):
        return False
    art_rej = getattr(ctx, "_artifact_rejection_spec", None)
    art_rem = getattr(ctx, "_artifact_removal_spec", None)
    if art_rej is not None and art_rej.normalized().is_active:
        return False
    if art_rem is not None and art_rem.normalized().is_active:
        return False
    return True


def build_stft_row_quality(
    starts: np.ndarray,
    fin_row: np.ndarray,
    amp_row: np.ndarray,
    flat_row: np.ndarray,
    clip_row: np.ndarray,
    peak_row: np.ndarray,
    target_2d: np.ndarray,
    segment_samples: int,
    sfreq: float,
    actual_start: float,
) -> tuple[list[dict[str, Any]], int]:
    row_quality: list[dict[str, Any]] = []
    bad_rows = 0
    for s_i, start_off in enumerate(starts):
        start_f = float(start_off)
        reasons: list[str] = []
        if not fin_row[s_i]:
            reasons.append("non_finite")
            non_fin = int(np.count_nonzero(~np.isfinite(target_2d[int(start_off):int(start_off) + segment_samples]).all(axis=1)))
            peak_val = None
        else:
            if amp_row[s_i]:
                reasons.append("amplitude_threshold")
            if flat_row[s_i]:
                reasons.append("flatline")
            if clip_row[s_i]:
                reasons.append("clipping")
            non_fin = 0
            peak_val = float(peak_row[s_i])
        if reasons:
            bad_rows += 1
        row_quality.append({
            "center_s": (start_f + segment_samples / 2.0) / sfreq + actual_start,
            "start_s": start_f / sfreq + actual_start,
            "end_s": (start_f + segment_samples) / sfreq + actual_start,
            "status": "clean" if not reasons else "bad",
            "reason": reasons[0] if reasons else None,
            "reasons": reasons,
            "peak_uv": peak_val,
            "gap": {"detected": not bool(fin_row[s_i]), "policy": "reject", "missing_samples": 0, "non_finite_samples": non_fin, "imputed": False},
            "transform_padding": _PAD_EV,
        })
    return row_quality, bad_rows


def quality_failure(quality: dict[str, Any]) -> AlgorithmFailure:
    return AlgorithmFailure(
        code="STFT_WINDOW_QUALITY_GATE_FAILED",
        message="当前窗口包含未通过 STFT 质量门的时频窗",
        detail=quality,
    )


def build_preprocessing_evidence(
    *,
    context_s: float,
    context_samples: int,
    read_start: int,
    read_end: int,
    start_idx: int,
    stop_idx: int,
    channel_name: str,
    resolved_spec_ev: dict[str, Any],
) -> dict[str, Any]:
    return {
        "algorithm_version": STFT_PREPROCESSING_VERSION,
        "scope": "bounded_window_with_finite_context",
        "context_s": context_s,
        "context_samples": context_samples,
        "read_range_samples": {"start": read_start, "end": read_end},
        "target_range_samples": {"start": start_idx, "end": stop_idx},
        "boundary_policy": "clamp_to_recording",
        "filter_phase": "zero_phase",
        "unit": "V",
        "channel_order": [channel_name],
        "gap_policy": "reject",
        "offline_preprocessing_spec": resolved_spec_ev,
    }


def gap_failure(preprocessing_ev: dict[str, Any], overlaps: list[dict[str, Any]]) -> tuple[AlgorithmFailure, dict[str, Any]]:
    qual = {
        "clean_segments": 0,
        "total_segments": 1,
        "clean_ratio": 0.0,
        "gate_failed": "bounded_source_gap",
        "rejected_reasons": ["source_gap"],
        "evidence": {
            "preprocessing": preprocessing_ev,
            "gap": {
                "detected": True,
                "policy": "reject",
                "imputed": False,
                "unavailable_intervals": overlaps,
            },
        },
    }
    return quality_failure(qual), {
        "calculation_trace": {"inner_valid_count": 0},
        "source_quality": qual,
        "spectral_evidence": qual["evidence"],
    }


def welch_gate_failure(
    checks: list[Any],
    segment_samples: int,
    overlap_samples: int,
    values_2d: np.ndarray,
    rejected_reasons: tuple[str, ...],
    clean_count: int,
    total_segments: int,
    preprocessing_ev: dict[str, Any],
) -> tuple[AlgorithmFailure, dict[str, Any]]:
    evidence = _spectral_evidence(
        checks, transform_padding=_PAD_OBJ, values=values_2d, expected_samples=segment_samples,
    )
    evidence["welch"]["overlap_samples"] = overlap_samples
    qual = {
        "clean_segments": clean_count,
        "total_segments": total_segments,
        "clean_ratio": (clean_count / total_segments) if total_segments else 0.0,
        "gate_failed": "low_quality",
        "rejected_reasons": list(rejected_reasons),
        "evidence": {**evidence, "preprocessing": preprocessing_ev},
    }
    return quality_failure(qual), {
        "calculation_trace": {"inner_valid_count": 0},
        "source_quality": qual,
        "spectral_evidence": qual["evidence"],
    }


def build_window_payload_meta(
    *,
    row_quality: list[dict[str, Any]],
    bad_rows: int,
    n_segs: int,
    output_low: float,
    output_high: float,
    low_hz: float,
    high_hz: float,
    notch_hz: float | None,
    prep_ev: dict[str, Any],
    channel_name: str,
    start_idx: int,
    stop_idx: int,
    sfreq: float,
    montage_id: str,
    montage_fingerprint: str,
) -> dict[str, Any]:
    return {
        "spectrogram_contract_version": SPECTROGRAM_VERSION,
        "segment_s": 4.0,
        "step_s": 1.0,
        "times_s": [item["center_s"] for item in row_quality],
        "frequency_range_hz": {"low_hz": output_low, "high_hz": output_high},
        "filter_frequency_range_hz": {"low_hz": float(low_hz), "high_hz": float(high_hz)},
        "notch_hz": notch_hz,
        "preprocessing": prep_ev,
        "typed_source_request": {
            "roles": [channel_name],
            "channel_order": [channel_name],
            "start_sample": start_idx,
            "end_sample": stop_idx,
            "sfreq_hz": float(sfreq),
            "signal_input_unit": "V",
            "service_density_unit": "uV^2/Hz",
            "algorithm_density_unit": "V^2/Hz",
            "montage_id": montage_id,
            "montage_fingerprint": montage_fingerprint,
            "preprocessing_scope": "bounded_window_with_finite_context",
            "filter_low_hz": float(low_hz),
            "filter_high_hz": float(high_hz),
            "output_low_hz": output_low,
            "output_high_hz": output_high,
            "notch_hz": notch_hz,
            "representation": "spectrogram",
            "quality_policy": "strict",
        },
        "quality": {
            "windows": row_quality,
            "clean_windows": n_segs - bad_rows,
            "total_windows": n_segs,
            "bad_windows": bad_rows,
            "evidence": {
                "schema_version": "spectrogram-window-evidence-v1",
                "transform_padding": _PAD_EV,
                "gap_detected_windows": sum(bool(item["gap"]["detected"]) for item in row_quality),
            },
        },
    }
