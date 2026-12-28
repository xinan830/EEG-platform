"""Pure NumPy input contract primitives for offline SpikeNet2 IED candidate screening.

Zero PyTorch / ONNX / service dependencies. Strictly reproduces the official
prediction path: ``BonoboDataset -> CDAC_combine_montage -> extremes_remover -> q95``.
"""

from __future__ import annotations

from fractions import Fraction
import math
from typing import Mapping, Sequence

import numpy as np

from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_ACCEPTED_ALIASES,
    SPIKENET2_AUXILIARY_CHANNEL_KEYS,
    SPIKENET2_BIPOLAR_18_PAIRS,
    SPIKENET2_COMBINED_37_CHANNELS,
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_MONO_19_CHANNELS,
    SPIKENET2_NORM_EPS,
    SPIKENET2_NORM_QUANTILE,
    SPIKENET2_PP_MAX_UV,
    SPIKENET2_PP_MIN_UV,
    SPIKENET2_TRIAL_STEP_SAMPLES,
    SPIKENET2_VOLTS_TO_UV,
    SPIKENET2_WINDOW_SAMPLES,
    SpikeNet2ChannelMapping,
    SpikeNet2EligibilityIssue,
    SpikeNet2GridWindow,
    SpikeNet2WindowPreprocessResult,
)

_CANONICAL_UPPER = {name.upper(): name for name in SPIKENET2_MONO_19_CHANNELS}
_MONO_INDEX = {name: idx for idx, name in enumerate(SPIKENET2_MONO_19_CHANNELS)}
_BIPOLAR_POS_IDX = np.array([_MONO_INDEX[pos] for pos, _ in SPIKENET2_BIPOLAR_18_PAIRS], dtype=np.intp)
_BIPOLAR_NEG_IDX = np.array([_MONO_INDEX[neg] for _, neg in SPIKENET2_BIPOLAR_18_PAIRS], dtype=np.intp)
_VOLT_UNITS = frozenset({"v", "volt", "volts"})
_REFERENCE_SUFFIXES = ("-REF", "-AVG", "-CAR", "-LE", "-A1", "-A2", "-M1", "-M2")


def _strip_eeg_label(name: str) -> str:
    cleaned = name.strip()
    upper = cleaned.upper()
    if upper.startswith("EEG "):
        cleaned = cleaned[4:].strip()
        upper = cleaned.upper()
    for suffix in _REFERENCE_SUFFIXES:
        if upper.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
            break
    return cleaned


def _is_auxiliary(label: str, role: str | None) -> bool:
    if role is not None and role.strip().upper() not in {"", "EEG"}:
        return True
    key = label.upper()
    if key in SPIKENET2_AUXILIARY_CHANNEL_KEYS:
        return True
    return key.startswith(("ECG", "EKG", "EOG", "EMG", "RESP", "STI", "TRIG"))


def acquisition_reference_issue(labels: Sequence[str]) -> SpikeNet2EligibilityIssue | None:
    """Check original physical labels before an imported channel map can hide references."""
    suffixes = {next((s for s in _REFERENCE_SUFFIXES if n.strip().upper().endswith(s)), "")
                for n in labels}
    bipolar = any(_strip_eeg_label(n).upper().split("-")[-1] in _CANONICAL_UPPER
                  and "-" in _strip_eeg_label(n) for n in labels)
    if len(suffixes) != 1 or bipolar:
        return SpikeNet2EligibilityIssue(code="SPIKENET2_REFERENCE_UNSUPPORTED",
            message="原始电极参考混用或为双极导联，无法安全重建。")
    if "" in suffixes:
        return SpikeNet2EligibilityIssue(code="SPIKENET2_CONFIRM_REFERENCE",
            message="原始标签未注明参考，请核实 19 导共享同一采集参考。")
    return None


def resolve_spikenet2_19_channels(
    channel_names: Sequence[str],
    *,
    channel_roles: Mapping[str, str] | None = None,
    unit_by_channel: Mapping[str, str] | None = None,
    reference_kind: str | None = None,
    is_common_reference: bool = True,
    verified_aliases: Mapping[str, str] | None = None,
) -> tuple[SpikeNet2ChannelMapping | None, tuple[SpikeNet2EligibilityIssue, ...]]:
    """Map recording source channels to the fixed 19-channel order without guessing."""
    issues: list[SpikeNet2EligibilityIssue] = []

    ref_norm = (reference_kind or "").strip().lower()
    if not is_common_reference or ref_norm in {"bipolar", "bipolar_only", "mixed", "unknown"}:
        issues.append(SpikeNet2EligibilityIssue(
            code="SPIKENET2_REFERENCE_UNSUPPORTED",
            message="输入信号不是可证实的共享参考（例如纯双极或混合参考），禁止推断重建。",
        ))

    allowed_aliases = {k.upper(): v for k, v in (verified_aliases if verified_aliases is not None else SPIKENET2_ACCEPTED_ALIASES).items()}
    canonical_hits: dict[str, list[tuple[int, str, bool]]] = {ch: [] for ch in SPIKENET2_MONO_19_CHANNELS}
    excluded: list[str] = []

    for idx, raw_name in enumerate(channel_names):
        role = channel_roles.get(raw_name) if channel_roles else None
        base = _strip_eeg_label(raw_name)
        key = base.upper()
        if _is_auxiliary(base, role):
            excluded.append(raw_name)
            continue
        if "-" in base:
            # Unresolved bipolar label like Fp1-F7 (after reference suffix stripping).
            issues.append(SpikeNet2EligibilityIssue(
                code="SPIKENET2_REFERENCE_UNSUPPORTED",
                message=f"检测到疑似双极差分通道 {raw_name}，SpikeNet2 需要可证实的 19 导共享参考源。",
                channels=(raw_name,),
            ))
            continue
        if key in _CANONICAL_UPPER:
            canonical_hits[_CANONICAL_UPPER[key]].append((idx, raw_name, False))
        elif key in allowed_aliases and allowed_aliases[key] in canonical_hits:
            canonical_hits[allowed_aliases[key]].append((idx, raw_name, True))
        else:
            excluded.append(raw_name)

    source_indices: list[int] = []
    source_names: list[str] = []
    alias_map: dict[str, str] = {}
    missing: list[str] = []

    for canonical in SPIKENET2_MONO_19_CHANNELS:
        hits = canonical_hits[canonical]
        if not hits:
            missing.append(canonical)
            continue
        if len(hits) > 1:
            has_alias = any(is_alias for _, _, is_alias in hits)
            code = "SPIKENET2_CHANNEL_ALIAS_CONFLICT" if has_alias else "SPIKENET2_DUPLICATE_CHANNEL"
            hit_names = tuple(name for _, name, _ in hits)
            issues.append(SpikeNet2EligibilityIssue(
                code=code,
                message=f"标准通道 {canonical} 存在冲突或重复匹配：{', '.join(hit_names)}。",
                channels=hit_names,
            ))
            continue
        idx, raw_name, is_alias = hits[0]
        source_indices.append(idx)
        source_names.append(raw_name)
        if is_alias:
            alias_map[raw_name] = canonical

    if missing:
        issues.append(SpikeNet2EligibilityIssue(
            code="SPIKENET2_MISSING_REQUIRED_CHANNELS",
            message=f"缺少 SpikeNet2 必需的 19 导电极：{', '.join(missing)}（禁止插值或补零）。",
            channels=tuple(missing),
        ))

    references = {
        next((suffix for suffix in _REFERENCE_SUFFIXES if name.strip().upper().endswith(suffix)), "-REF")
        for name in source_names
    }
    if len(references) > 1:
        issues.append(SpikeNet2EligibilityIssue(
            code="SPIKENET2_REFERENCE_UNSUPPORTED",
            message="必需电极参考不一致，不能直接构建双极与平均参考导联。",
            channels=tuple(source_names),
        ))

    if unit_by_channel is not None and source_names:
        bad_units = [
            name for name in source_names
            if str(unit_by_channel.get(name, "")).strip().lower() not in _VOLT_UNITS
        ]
        if bad_units:
            issues.append(SpikeNet2EligibilityIssue(
                code="SPIKENET2_UNIT_UNKNOWN",
                message=f"通道物理单位未知或不是伏特（V）：{', '.join(bad_units)}。",
                channels=tuple(bad_units),
            ))

    if issues:
        return None, tuple(issues)

    return (
        SpikeNet2ChannelMapping(
            canonical_channels=SPIKENET2_MONO_19_CHANNELS,
            source_indices=tuple(source_indices),
            source_names=tuple(source_names),
            alias_map=alias_map,
            excluded_channels=tuple(excluded),
        ),
        (),
    )


def volts_to_microvolts_once(signal_volts: np.ndarray) -> np.ndarray:
    """Convert calibrated float64 Volts [19, N] to float64 µV exactly once."""
    if signal_volts.ndim != 2 or signal_volts.shape[0] != len(SPIKENET2_MONO_19_CHANNELS):
        raise ValueError(
            f"Expected 2D array with shape ({len(SPIKENET2_MONO_19_CHANNELS)}, N), got {signal_volts.shape}."
        )
    if signal_volts.dtype != np.float64:
        raise ValueError(f"Expected calibrated float64 Volts input, got dtype {signal_volts.dtype}.")
    return signal_volts * SPIKENET2_VOLTS_TO_UV


def build_spikenet2_37_montage(mono_19_uv: np.ndarray) -> np.ndarray:
    """Build 18 longitudinal/midline bipolar + 19 common-average channels from 19-ch µV."""
    arr = np.asarray(mono_19_uv, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] != len(SPIKENET2_MONO_19_CHANNELS):
        raise ValueError(f"Expected (19, T) µV input, got {arr.shape}.")
    bipolar = arr[_BIPOLAR_POS_IDX, :] - arr[_BIPOLAR_NEG_IDX, :]
    avg_ref = arr - np.mean(arr, axis=0, keepdims=True)
    return np.vstack((bipolar, avg_ref))


def preprocess_spikenet2_window(mono_19_window_uv: np.ndarray) -> SpikeNet2WindowPreprocessResult:
    """Transform one (19, 128) µV window into model-ready float32 (37, 128).

    Matches ``BonoboDataset._preprocess`` with ``CDAC_combine_montage`` and
    ``extremes_remover(signal_max=2000, signal_min=20)`` in prediction.ipynb.
    """
    arr = np.asarray(mono_19_window_uv, dtype=np.float64)
    expected = (len(SPIKENET2_MONO_19_CHANNELS), SPIKENET2_WINDOW_SAMPLES)
    if arr.shape != expected:
        raise ValueError(f"Expected window shape {expected}, got {arr.shape}.")
    if not np.all(np.isfinite(arr)):
        return SpikeNet2WindowPreprocessResult(
            tensor_f32=None,
            suppressed_channel_indices=(),
            suppressed_channel_names=(),
            is_valid=False,
            invalid_reason="non_finite_input",
        )

    combined = build_spikenet2_37_montage(arr)
    suppressed: list[int] = []
    low_mask = 0
    high_mask = 0
    for ch_idx in range(combined.shape[0]):
        row = combined[ch_idx, :]
        pp = float(row.max() - row.min())
        if pp < SPIKENET2_PP_MIN_UV:
            combined[ch_idx, :] = 0.0
            suppressed.append(ch_idx)
            low_mask |= 1 << ch_idx
        elif pp > SPIKENET2_PP_MAX_UV:
            combined[ch_idx, :] = 0.0
            suppressed.append(ch_idx)
            high_mask |= 1 << ch_idx

    suppressed_tuple = tuple(suppressed)
    suppressed_names = tuple(SPIKENET2_COMBINED_37_CHANNELS[idx] for idx in suppressed_tuple)
    if len(suppressed_tuple) == len(SPIKENET2_COMBINED_37_CHANNELS):
        return SpikeNet2WindowPreprocessResult(
            tensor_f32=None,
            suppressed_channel_indices=suppressed_tuple,
            suppressed_channel_names=suppressed_names,
            is_valid=False,
            invalid_reason="all_channels_suppressed",
            suppressed_low_mask=low_mask,
            suppressed_high_mask=high_mask,
        )

    q95 = np.quantile(np.abs(combined), q=SPIKENET2_NORM_QUANTILE, method="linear", axis=-1, keepdims=True)
    normalized = (combined / (q95 + SPIKENET2_NORM_EPS)).astype(np.float32)
    if not np.all(np.isfinite(normalized)):
        return SpikeNet2WindowPreprocessResult(
            tensor_f32=None,
            suppressed_channel_indices=suppressed_tuple,
            suppressed_channel_names=suppressed_names,
            is_valid=False,
            invalid_reason="non_finite_normalized",
            suppressed_low_mask=low_mask,
            suppressed_high_mask=high_mask,
        )

    return SpikeNet2WindowPreprocessResult(
        tensor_f32=normalized,
        suppressed_channel_indices=suppressed_tuple,
        suppressed_channel_names=suppressed_names,
        is_valid=True,
        invalid_reason=None,
        suppressed_low_mask=low_mask,
        suppressed_high_mask=high_mask,
    )


def plan_spikenet2_grid_windows(
    start_s: float,
    end_s: float,
    *,
    sfreq_hz: float,
    total_samples: int,
    step_samples: int = SPIKENET2_TRIAL_STEP_SAMPLES,
) -> tuple[SpikeNet2GridWindow, ...]:
    """Plan complete 128 Hz windows anchored at recording origin 0.

    Maps each window endpoint [grid_start, grid_end) to raw sample indices using
    exact rational ceiling so full-recording and chunked scans agree on shared windows.
    """
    if sfreq_hz <= 0 or not math.isfinite(sfreq_hz):
        raise ValueError(f"sfreq_hz must be positive finite, got {sfreq_hz}.")
    if total_samples < 0:
        raise ValueError(f"total_samples must be non-negative, got {total_samples}.")
    if step_samples <= 0 or step_samples > SPIKENET2_WINDOW_SAMPLES:
        raise ValueError(f"step_samples must be in [1, {SPIKENET2_WINDOW_SAMPLES}], got {step_samples}.")
    if not (math.isfinite(start_s) and math.isfinite(end_s)) or end_s <= start_s:
        return ()

    sfreq_frac = Fraction(sfreq_hz).limit_denominator(10_000)
    grid_rate = Fraction(SPIKENET2_MODEL_SFREQ_HZ)
    scale = sfreq_frac / grid_rate
    req_start = max(Fraction(0), Fraction(start_s).limit_denominator(1_000_000))
    req_end = min(Fraction(total_samples) / sfreq_frac, Fraction(end_s).limit_denominator(1_000_000))
    if req_end - req_start < Fraction(SPIKENET2_WINDOW_SAMPLES, SPIKENET2_MODEL_SFREQ_HZ):
        return ()

    min_grid_start = math.ceil(req_start * grid_rate)
    max_grid_start = math.floor(req_end * grid_rate) - SPIKENET2_WINDOW_SAMPLES
    if max_grid_start < min_grid_start:
        return ()

    first_k = max(0, math.ceil(Fraction(min_grid_start, step_samples)))
    last_k = max_grid_start // step_samples
    windows: list[SpikeNet2GridWindow] = []
    for k in range(first_k, last_k + 1):
        g_start = k * step_samples
        g_end = g_start + SPIKENET2_WINDOW_SAMPLES
        raw_start = math.ceil(Fraction(g_start) * scale)
        raw_end = math.ceil(Fraction(g_end) * scale)
        if raw_start < 0 or raw_end > total_samples or raw_end <= raw_start:
            continue
        t_start = float(Fraction(g_start, SPIKENET2_MODEL_SFREQ_HZ))
        t_end = float(Fraction(g_end, SPIKENET2_MODEL_SFREQ_HZ))
        windows.append(SpikeNet2GridWindow(
            window_index=k,
            grid_start_sample=g_start,
            grid_end_sample=g_end,
            raw_start_sample=raw_start,
            raw_end_sample=raw_end,
            start_s=t_start,
            end_s=t_end,
        ))
    return tuple(windows)
