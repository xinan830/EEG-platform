"""Frequency-band presets, narrow-band quality policy, and boundary-gap detection."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Sequence

import numpy as np

from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ

_BAND_MAP: dict[str, tuple[float, float]] = {
    name: (float(low), float(high)) for name, low, high in FREQUENCY_BANDS_HZ
}

SOURCE_LOCALIZATION_BAND_PRESETS: dict[str, tuple[float, float, str]] = {
    "broadband": (1.0, 40.0, "宽带 (1–40 Hz)"),
    "delta": (*_BAND_MAP["delta"], "Delta (1–4 Hz)"),
    "theta": (*_BAND_MAP["theta"], "Theta (4–8 Hz)"),
    "alpha": (*_BAND_MAP["alpha"], "Alpha (8–13 Hz)"),
    "beta": (*_BAND_MAP["beta"], "Beta (13–30 Hz)"),
    "low_gamma": (30.0, 40.0, "Low Gamma (30–40 Hz)"),
}
MAX_SOURCE_LOCALIZATION_HIGH_HZ = 45.0


@dataclass(frozen=True)
class ResolvedFrequencyBand:
    """Validated canonical frequency band for source localization."""

    band_id: str
    band_label: str
    low_hz: float
    high_hz: float
    is_narrowband: bool


@dataclass(frozen=True)
class BandQualityPolicy:
    """Filter-edge transient guard, clean-run length, and duration thresholds."""

    edge_trim_s: float
    min_clean_run_s: float
    min_effective_clean_duration_s: float
    warnings: tuple[str, ...]


def resolve_frequency_band(
    frequency_band: str | None,
    low_hz: float,
    high_hz: float,
) -> ResolvedFrequencyBand:
    """Validate and resolve canonical band identity from preset or custom Hz bounds."""
    if not (math.isfinite(low_hz) and math.isfinite(high_hz)):
        raise ValueError("频段起止频率必须为有限数值。")
    if low_hz < 0.5:
        raise ValueError("低频截止频率不得低于 0.5 Hz。")
    if high_hz > MAX_SOURCE_LOCALIZATION_HIGH_HZ:
        raise ValueError("高频截止频率不得超过 45.0 Hz（避免 50 Hz 工频陷波通带失真）。")
    if high_hz <= low_hz:
        raise ValueError("high_hz 必须严格大于 low_hz。")
    if (high_hz - low_hz) < 1.0:
        raise ValueError("分析频段宽度至少需要 1.0 Hz。")

    if frequency_band in SOURCE_LOCALIZATION_BAND_PRESETS:
        p_low, p_high, p_label = SOURCE_LOCALIZATION_BAND_PRESETS[frequency_band]
        if not (math.isclose(low_hz, p_low, abs_tol=1e-6) and math.isclose(high_hz, p_high, abs_tol=1e-6)):
            raise ValueError(f"频段预设 {frequency_band} 与 low_hz/high_hz ({low_hz:g}–{high_hz:g} Hz) 不一致。")
        return ResolvedFrequencyBand(
            band_id=frequency_band,
            band_label=p_label,
            low_hz=p_low,
            high_hz=p_high,
            is_narrowband=(frequency_band != "broadband"),
        )

    if frequency_band is None:
        for pid, (p_low, p_high, p_label) in SOURCE_LOCALIZATION_BAND_PRESETS.items():
            if math.isclose(low_hz, p_low, abs_tol=1e-6) and math.isclose(high_hz, p_high, abs_tol=1e-6):
                return ResolvedFrequencyBand(
                    band_id=pid,
                    band_label=p_label,
                    low_hz=p_low,
                    high_hz=p_high,
                    is_narrowband=(pid != "broadband"),
                )
        return ResolvedFrequencyBand(
            band_id="custom",
            band_label=f"自定义 ({low_hz:g}–{high_hz:g} Hz)",
            low_hz=float(low_hz),
            high_hz=float(high_hz),
            is_narrowband=(high_hz - low_hz < 30.0 or low_hz >= 4.0),
        )

    if frequency_band == "custom":
        return ResolvedFrequencyBand(
            band_id="custom",
            band_label=f"自定义 ({low_hz:g}–{high_hz:g} Hz)",
            low_hz=float(low_hz),
            high_hz=float(high_hz),
            is_narrowband=(high_hz - low_hz < 30.0 or low_hz >= 4.0),
        )

    raise ValueError(f"不支持的频段标识：{frequency_band}")


def compute_band_quality_policy(band: ResolvedFrequencyBand, notch_hz: float | None) -> BandQualityPolicy:
    """Compute edge-transient trim, minimum clean-run length, and scientific warnings."""
    if not band.is_narrowband:
        return BandQualityPolicy(
            edge_trim_s=0.0,
            min_clean_run_s=0.0,
            min_effective_clean_duration_s=2.0,
            warnings=(),
        )

    edge_trim_s = round(min(1.0, max(0.25, 1.0 / band.low_hz)), 4)
    min_clean_run_s = round(max(2.0, 2.0 / band.low_hz) + 2.0 * edge_trim_s, 4)
    if band.low_hz < 4.0:
        min_effective_clean_duration_s = 8.0
    elif band.low_hz < 8.0:
        min_effective_clean_duration_s = 4.0
    else:
        min_effective_clean_duration_s = 3.0

    warnings: list[str] = []
    if band.low_hz < 4.0:
        warnings.append("Delta 低频段易受慢漂移和眼动残余影响，边缘已做瞬态保护，建议窗口 ≥ 20 秒。")
    if band.high_hz >= 30.0:
        warnings.append("高频段 (≥30 Hz) 易受肌电伪迹污染，建议开启伪迹剔除并谨慎解读。")
    if notch_hz is not None and (band.low_hz - 2.0) <= notch_hz <= (band.high_hz + 2.0):
        warnings.append(f"目标频段接近 {notch_hz:g} Hz 工频陷波，邻近频率可能存在幅值衰减。")
    return BandQualityPolicy(
        edge_trim_s=edge_trim_s,
        min_clean_run_s=min_clean_run_s,
        min_effective_clean_duration_s=min_effective_clean_duration_s,
        warnings=tuple(warnings),
    )


def build_window_artifact_mask(
    artifact_intervals: Any,
    kept_names: Sequence[str],
    start_sample: int,
    window_len: int,
) -> np.ndarray:
    """Build boolean mask of artifact samples inside [start_sample, start_sample + window_len)."""
    mask = np.zeros(window_len, dtype=bool)
    kept_fold = {c.casefold() for c in kept_names}
    for seg in artifact_intervals or ():
        seg_chs = {str(c).casefold() for c in (getattr(seg, "channels", ()) or ())}
        if seg_chs and not (seg_chs & kept_fold):
            continue
        rel_s = max(0, int(seg.start_sample) - start_sample)
        rel_e = min(window_len, int(seg.end_sample) - start_sample)
        if rel_e > rel_s:
            mask[rel_s:rel_e] = True
    return mask


def build_padded_valid_mask(
    prepared_data: np.ndarray,
    kept_indices: Sequence[int],
    artifact_intervals: Any,
    kept_names: Sequence[str],
    reject_artifacts: bool,
    start_sample: int,
    end_sample: int,
    total_samples: int,
    *,
    orig_sfreq: float,
    edge_trim_s: float,
    min_clean_run_s: float,
) -> tuple[np.ndarray, int, int]:
    """Build valid-sample mask padded around [start_sample, end_sample) for true continuous clean-run bounds."""
    trim_n = int(math.ceil(edge_trim_s * orig_sfreq)) if edge_trim_s > 0.0 else 0
    min_band_n = int(math.ceil(min_clean_run_s * orig_sfreq)) if min_clean_run_s > 0.0 else 0
    pad_margin = max(trim_n, min_band_n) + 1
    pad_start = max(0, start_sample - pad_margin)
    pad_end = min(total_samples, end_sample + pad_margin)

    padded_finite = np.all(np.isfinite(prepared_data[pad_start:pad_end, kept_indices]), axis=1)
    if reject_artifacts:
        padded_art = build_window_artifact_mask(
            artifact_intervals, kept_names, pad_start, pad_end - pad_start
        )
        padded_valid = padded_finite & (~padded_art)
    else:
        padded_valid = padded_finite
    return padded_valid, pad_start, pad_end


def build_source_localization_cache_key(
    *,
    algorithm_version: str,
    model_id: str,
    model_version: str,
    manifest_sha256: str,
    vertex_mapping_id: str,
    display_surface_sha256: str,
    recording_id: str,
    source_identity: str,
    roles_sig: str,
    ordered_channels: Sequence[str],
    verified_reference: str,
    montage_snapshot_sha256: str | None,
    request_payload: dict[str, Any],
) -> str:
    """Build deterministic SHA-256 prefix cache key for a source localization request."""
    import hashlib
    import json

    payload = json.dumps(
        {
            "algo": algorithm_version,
            "model_id": model_id,
            "model_version": model_version,
            "manifest_sha256": manifest_sha256,
            "vertex_mapping_id": vertex_mapping_id,
            "display_surface_sha256": display_surface_sha256,
            "rec": recording_id,
            "src": source_identity,
            "roles": roles_sig,
            "channels": list(ordered_channels),
            "verified_ref": verified_reference,
            "montage_sha": montage_snapshot_sha256 or "",
            "req": request_payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def extract_artifact_removal_metadata(prepared: Any, rem_spec: Any) -> dict[str, Any]:
    """Extract normalized artifact removal & ICA provenance flags from prepared data."""
    rem_ev = getattr(prepared, "artifact_removal_evidence", None) or {}
    rem_method = str(rem_ev.get("method") or (rem_spec.method if rem_spec.is_active else "none"))
    rem_applied = bool(rem_ev.get("applied", False))
    rem_status = rem_ev.get("status")
    return {
        "requested": rem_spec.method if rem_spec.is_active else "none",
        "method": rem_method,
        "applied": rem_applied,
        "reason": str(rem_status) if rem_status and not rem_applied else None,
        "ica_applied": rem_applied and rem_method == "ica_infomax",
        "ica_model_fp": str(rem_ev["ica_fit_fingerprint"]) if rem_ev.get("ica_fit_fingerprint") else None,
        "ica_decision_digest": str(rem_ev["decision_digest"]) if rem_ev.get("decision_digest") else None,
    }


def collect_source_warnings(
    excluded_channels: Sequence[str],
    policy: BandQualityPolicy,
    slots: Sequence[Any],
) -> list[str]:
    """Assemble ordered scientific and data-quality warnings for the response."""
    warnings: list[str] = []
    if excluded_channels:
        warnings.append(f"已排除非皮层/非标准通道：{', '.join(excluded_channels)}")
    warnings.extend(policy.warnings)
    if any(getattr(s, "reason", None) == "FILTER_EDGE_TRANSIENT_GUARD" for s in slots):
        warnings.append(f"窄频带滤波边缘已自动隔离 {policy.edge_trim_s:.2f} s 瞬态过渡区。")
    if any(not getattr(s, "available", False) for s in slots):
        warnings.append("部分采样时刻位于坏段、边缘保护区或无效样本间隙，已保持不可用且未插值填充。")
    return warnings
