"""Pure YASA 0.7.0 sleep staging primitive operating on unfiltered Volts (float64)."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import mne
import numpy as np

from app.scientific.quality.sleep_staging import inspect_sleep_inputs, LOW_INPUT_STD_UV

SLEEP_STAGING_ALGORITHM_VERSION = "sleep-staging-yasa-v2"
SLEEP_EPOCH_DURATION_S = 30.0
MIN_SLEEP_DURATION_S = 300.0
MIN_SLEEP_EPOCHS = 10
MIN_SLEEP_SFREQ_HZ = 100.0
CANONICAL_STAGES: tuple[str, ...] = ("W", "N1", "N2", "N3", "R")

_CLASSIFIER_ASSET_NAMES: dict[tuple[bool, bool], str] = {
    (False, False): "clf_eeg_lgb_0.5.0.joblib",
    (True, False): "clf_eeg+eog_lgb_0.5.0.joblib",
    (False, True): "clf_eeg+emg_lgb_0.5.0.joblib",
    (True, True): "clf_eeg+eog+emg_lgb_0.5.0.joblib",
}

_STAGE_MAP = {
    "W": "W",
    "WAKE": "W",
    "N1": "N1",
    "N2": "N2",
    "N3": "N3",
    "R": "R",
    "REM": "R",
}


class SleepStagingUnavailableError(ValueError):
    """Structured error raised when sleep staging cannot run or engine assets are missing."""

    def __init__(self, code: str, message: str, *, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class SleepStagingEpochOutput:
    epoch_index: int
    start_s: float
    end_s: float
    stage: str
    confidence: float
    probabilities: dict[str, float]


@dataclass(frozen=True)
class SleepStagingStatisticsOutput:
    epoch_count: int
    epoch_duration_s: float
    tib_min: float
    spt_min: float | None
    tst_min: float
    waso_min: float | None
    sleep_efficiency_pct: float
    sleep_maintenance_efficiency_pct: float | None
    sleep_onset_latency_min: float | None
    rem_latency_min: float | None
    stage_durations_min: dict[str, float]
    stage_percentages: dict[str, float]


@dataclass(frozen=True)
class SleepStagingComputationResult:
    epochs: tuple[SleepStagingEpochOutput, ...]
    statistics: SleepStagingStatisticsOutput
    engine_name: str
    engine_version: str
    lightgbm_version: str | None
    classifier_model_id: str
    classifier_sha256: str
    trailing_unscored_s: float
    low_input_std_uv: dict[str, float]
    median_std_uv: dict[str, float]
    flags: list[list[str]]


@dataclass(frozen=True)
class RawEnginePrediction:
    stages: Sequence[str]
    probabilities: Sequence[Mapping[str, float]]
    statistics: Mapping[str, Any] | None = None
    engine_version: str = "0.7.0"
    lightgbm_version: str | None = None
    classifier_model_id: str = ""
    classifier_sha256: str = ""


EngineRunner = Callable[
    [mne.io.BaseRaw, str, str | None, str | None, Path, str, str],
    RawEnginePrediction,
]


def resolve_packaged_classifier(has_eog: bool, has_emg: bool) -> tuple[str, Path, str]:
    """Resolve the exact packaged YASA LightGBM classifier asset and its SHA-256."""
    asset_name = _CLASSIFIER_ASSET_NAMES[(bool(has_eog), bool(has_emg))]
    try:
        import yasa
    except Exception as exc:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"睡眠分期引擎 YASA 加载失败：{exc}",
            status_code=503,
        ) from exc

    asset_path = (Path(yasa.__file__).resolve().parent / "classifiers" / asset_name).resolve()
    if not asset_path.is_file():
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"睡眠分期模型资产缺失：{asset_name}",
            status_code=503,
        )
    sha256 = hashlib.sha256(asset_path.read_bytes()).hexdigest()
    return asset_name, asset_path, sha256


def _default_engine_runner(
    raw: mne.io.BaseRaw,
    eeg_name: str,
    eog_name: str | None,
    emg_name: str | None,
    classifier_path: Path,
    classifier_name: str,
    classifier_sha256: str,
) -> RawEnginePrediction:
    try:
        import lightgbm
        import yasa
    except Exception as exc:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"睡眠分期运行时依赖不可用：{exc}",
            status_code=503,
        ) from exc

    try:
        sls = yasa.SleepStaging(raw, eeg_name=eeg_name, eog_name=eog_name, emg_name=emg_name)
        hypno = sls.predict(path_to_model=str(classifier_path))
        proba_records = hypno.proba.to_dict(orient="records")
        stats = hypno.sleep_statistics()
        stages = [str(item) for item in hypno.hypno.tolist()]
    except SleepStagingUnavailableError:
        raise
    except Exception as exc:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"YASA 睡眠分期推理失败：{exc}",
            status_code=503,
        ) from exc

    return RawEnginePrediction(
        stages=stages,
        probabilities=proba_records,
        statistics=stats,
        engine_version=str(getattr(yasa, "__version__", "0.7.0")),
        lightgbm_version=str(getattr(lightgbm, "__version__", "")),
        classifier_model_id=classifier_name,
        classifier_sha256=classifier_sha256,
    )


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    numeric = float(value)
    return None if not math.isfinite(numeric) else numeric


def _canonicalize_stage(raw_stage: str) -> str:
    key = str(raw_stage).strip().upper()
    canonical = _STAGE_MAP.get(key)
    if canonical is None:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"睡眠分期返回了未受支持的阶段标签：{raw_stage!r}",
            status_code=503,
        )
    return canonical


def _normalize_probabilities(raw_row: Mapping[str, float]) -> dict[str, float]:
    mapped: dict[str, float] = {}
    for key, value in raw_row.items():
        canonical = _canonicalize_stage(key)
        prob = float(value)
        if canonical in mapped or not -1e-6 <= prob <= 1.0 + 1e-6:
            raise SleepStagingUnavailableError(
                "SLEEP_STAGING_ENGINE_UNAVAILABLE",
                f"睡眠分期概率值异常：{key}={value}",
                status_code=503,
            )
        mapped[canonical] = min(1.0, max(0.0, prob))
    total = sum(mapped.values())
    if len(mapped) != len(CANONICAL_STAGES) or abs(total - 1.0) > 1e-2:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"睡眠分期须返回全部 5 期且概率总和为 1（count={len(mapped)}, sum={total:.4f}）。",
            status_code=503,
        )
    return mapped


def compute_sleep_statistics(
    stages: Sequence[str],
    raw_stats: Mapping[str, Any] | None,
) -> SleepStagingStatisticsOutput:
    epoch_count = len(stages)
    tib_min = epoch_count * (SLEEP_EPOCH_DURATION_S / 60.0)
    counts = {stage: sum(1 for s in stages if s == stage) for stage in CANONICAL_STAGES}
    durations = {stage: counts[stage] * (SLEEP_EPOCH_DURATION_S / 60.0) for stage in CANONICAL_STAGES}
    tst_min = tib_min - durations["W"]
    sleep_indices = [idx for idx, s in enumerate(stages) if s != "W"]

    if sleep_indices:
        first_sleep = sleep_indices[0]
        last_sleep = sleep_indices[-1]
        spt_min: float | None = (last_sleep - first_sleep + 1) * (SLEEP_EPOCH_DURATION_S / 60.0)
        waso_min: float | None = sum(
            1 for idx in range(first_sleep, last_sleep + 1) if stages[idx] == "W"
        ) * (SLEEP_EPOCH_DURATION_S / 60.0)
        sme_pct: float | None = (tst_min / spt_min) * 100.0 if spt_min > 0 else None
        sol_min: float | None = first_sleep * (SLEEP_EPOCH_DURATION_S / 60.0)
    else:
        spt_min, waso_min, sme_pct, sol_min = 0.0, None, None, None

    first_rem = next((idx for idx, stage in enumerate(stages) if stage == "R"), None)
    rem_lat_min = first_rem * (SLEEP_EPOCH_DURATION_S / 60.0) if first_rem is not None else None

    if raw_stats:
        tib_min = float(_optional_float(raw_stats.get("TIB")) or tib_min)
        tst_min = float(_optional_float(raw_stats.get("TST")) if _optional_float(raw_stats.get("TST")) is not None else tst_min)
        spt_min = _optional_float(raw_stats.get("SPT")) if "SPT" in raw_stats else spt_min
        waso_min = _optional_float(raw_stats.get("WASO")) if "WASO" in raw_stats else waso_min
        se_pct = float(_optional_float(raw_stats.get("SE")) if _optional_float(raw_stats.get("SE")) is not None else ((tst_min / tib_min) * 100.0 if tib_min > 0 else 0.0))
        sme_pct = _optional_float(raw_stats.get("SME")) if "SME" in raw_stats else sme_pct
        sol_min = _optional_float(raw_stats.get("SOL")) if "SOL" in raw_stats else sol_min
    else:
        se_pct = (tst_min / tib_min) * 100.0 if tib_min > 0 else 0.0

    percentages = {
        "W": (durations["W"] / tib_min) * 100.0 if tib_min > 0 else 0.0,
        "N1": (durations["N1"] / tst_min) * 100.0 if tst_min > 0 else 0.0,
        "N2": (durations["N2"] / tst_min) * 100.0 if tst_min > 0 else 0.0,
        "N3": (durations["N3"] / tst_min) * 100.0 if tst_min > 0 else 0.0,
        "R": (durations["R"] / tst_min) * 100.0 if tst_min > 0 else 0.0,
    }
    return SleepStagingStatisticsOutput(
        epoch_count=epoch_count,
        epoch_duration_s=SLEEP_EPOCH_DURATION_S,
        tib_min=tib_min,
        spt_min=spt_min,
        tst_min=tst_min,
        waso_min=waso_min,
        sleep_efficiency_pct=min(100.0, max(0.0, se_pct)),
        sleep_maintenance_efficiency_pct=min(100.0, max(0.0, sme_pct)) if sme_pct is not None else None,
        sleep_onset_latency_min=sol_min,
        rem_latency_min=rem_lat_min,
        stage_durations_min=durations,
        stage_percentages=percentages,
    )


def complete_sleep_epoch_extent(sample_count: int, sfreq_hz: float) -> tuple[int, int, float]:
    """Return epoch count, scored source samples and unscored seconds on the recording clock."""
    if not math.isfinite(sfreq_hz) or sfreq_hz <= 0:
        return 0, 0, 0.0
    duration_s = sample_count / sfreq_hz
    count = math.floor(duration_s / SLEEP_EPOCH_DURATION_S)
    scored_s = count * SLEEP_EPOCH_DURATION_S
    # A sample at index i belongs to the scored prefix exactly when i / sfreq < scored_s.
    scored_samples = min(sample_count, math.ceil(scored_s * sfreq_hz))
    return count, scored_samples, duration_s - scored_s


def run_yasa_sleep_staging(
    signals_v: np.ndarray,
    sfreq_hz: float,
    *,
    eeg_name: str,
    eog_name: str | None = None,
    emg_name: str | None = None,
    total_samples: int | None = None,
    engine_runner: EngineRunner | None = None,
) -> SleepStagingComputationResult:
    """Run YASA 0.7.0 sleep staging on unfiltered physical Volts (samples, channels)."""
    sfreq = float(sfreq_hz)
    if not math.isfinite(sfreq) or sfreq < MIN_SLEEP_SFREQ_HZ:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_SAMPLING_RATE_TOO_LOW",
            f"睡眠分期要求采样率 >= {MIN_SLEEP_SFREQ_HZ:.0f} Hz（当前 {sfreq:.2f} Hz）。",
        )

    arr = np.asarray(signals_v, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] < 1:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_CHANNEL_INVALID",
            "睡眠分期输入样本矩阵格式无效。",
        )

    effective_total = int(arr.shape[0] if total_samples is None else total_samples)
    epoch_count, scored_samples, trailing_unscored_s = complete_sleep_epoch_extent(effective_total, sfreq)
    if epoch_count < MIN_SLEEP_EPOCHS:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_RECORDING_TOO_SHORT",
            f"睡眠分期至少需要 {MIN_SLEEP_DURATION_S:.0f} 秒（{MIN_SLEEP_EPOCHS} 个完整 30 秒 epoch）。",
        )

    scored_v = np.ascontiguousarray(arr[:scored_samples, :], dtype=np.float64)
    if len(scored_v) != scored_samples or not np.all(np.isfinite(scored_v)):
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED",
            "睡眠分期所选通道在有效区间内存在缺失或非有限样本，禁止补零。",
        )

    ch_names = [eeg_name]
    ch_types = ["eeg"]
    if eog_name is not None:
        ch_names.append(eog_name)
        ch_types.append("eog")
    if emg_name is not None:
        ch_names.append(emg_name)
        ch_types.append("emg")
    if scored_v.shape[1] != len(ch_names):
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_CHANNEL_INVALID",
            "睡眠分期输入样本列数与所选通道数量不一致。",
        )

    try:
        amplitudes, flags = inspect_sleep_inputs(scored_v, sfreq, epoch_count, 30, ch_names)
    except ValueError as exc:
        raise SleepStagingUnavailableError("SLEEP_STAGING_FLAT_SIGNAL", str(exc)) from exc
    info = mne.create_info(ch_names=ch_names, sfreq=sfreq, ch_types=ch_types)
    raw = mne.io.RawArray(scored_v.T, info, verbose=False)

    if engine_runner is None:
        asset_name, asset_path, asset_sha = resolve_packaged_classifier(
            eog_name is not None, emg_name is not None
        )
        raw_pred = _default_engine_runner(
            raw, eeg_name, eog_name, emg_name, asset_path, asset_name, asset_sha
        )
    else:
        asset_name = _CLASSIFIER_ASSET_NAMES[(eog_name is not None, emg_name is not None)]
        raw_pred = engine_runner(raw, eeg_name, eog_name, emg_name, Path(asset_name), asset_name, "test-sha256")

    if len(raw_pred.stages) != epoch_count or len(raw_pred.probabilities) != epoch_count:
        raise SleepStagingUnavailableError(
            "SLEEP_STAGING_ENGINE_UNAVAILABLE",
            f"睡眠分期输出长度不匹配：期望 {epoch_count} 个 epoch，实际 {len(raw_pred.stages)}。",
            status_code=503,
        )

    canonical_stages = [_canonicalize_stage(s) for s in raw_pred.stages]
    epochs: list[SleepStagingEpochOutput] = []
    for idx, (stage, raw_prob) in enumerate(zip(canonical_stages, raw_pred.probabilities)):
        probs = _normalize_probabilities(raw_prob)
        if probs[stage] + 1e-6 < max(probs.values()):
            raise SleepStagingUnavailableError("SLEEP_STAGING_ENGINE_UNAVAILABLE",
                                              "分期标签与模型概率不一致，请核对模型版本。", status_code=503)
        epochs.append(
            SleepStagingEpochOutput(
                epoch_index=idx,
                start_s=float(idx * SLEEP_EPOCH_DURATION_S),
                end_s=float((idx + 1) * SLEEP_EPOCH_DURATION_S),
                stage=stage,
                confidence=probs[stage],
                probabilities=probs,
            )
        )

    stats = compute_sleep_statistics(canonical_stages, raw_pred.statistics)
    return SleepStagingComputationResult(
        epochs=tuple(epochs),
        statistics=stats,
        engine_name="yasa",
        engine_version=raw_pred.engine_version,
        lightgbm_version=raw_pred.lightgbm_version,
        classifier_model_id=raw_pred.classifier_model_id or asset_name,
        classifier_sha256=raw_pred.classifier_sha256 or "unknown",
        trailing_unscored_s=trailing_unscored_s,
        median_std_uv=amplitudes, flags=flags,
        low_input_std_uv={role: amplitudes[name] for role, name in (("EEG", eeg_name), ("EOG", eog_name))
                          if name and amplitudes[name] < LOW_INPUT_STD_UV},
    )
