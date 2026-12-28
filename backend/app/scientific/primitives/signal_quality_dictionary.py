"""Metric dictionary and threshold constants for EEG Signal Quality Assessment Center (G2)."""

from __future__ import annotations

from typing import Any

from app.scientific.contracts.analysis_defaults import SIGNAL_QUALITY_ALGORITHM_VERSION, THRESHOLD_VERSION

FLATLINE_STD_THRESHOLD_UV = 0.5
PTP_ANOMALY_THRESHOLD_UV = 150.0
LINE_NOISE_WARNING_DB = 6.0
LINE_NOISE_SEVERE_DB = 12.0
BRIDGING_CORR_THRESHOLD = 0.995
EMG_HIGH_FREQ_RATIO_THRESHOLD = 0.35
EOG_DELTA_RATIO_THRESHOLD = 0.60

SIGNAL_QUALITY_METRIC_DICTIONARY: tuple[dict[str, Any], ...] = (
    *({
        "id": metric, "name_zh": label, "definition": definition, "unit": unit,
        "window_s": 4.0, "step_s": 2.0, "min_samples": minimum,
        "min_sfreq_hz": 108.0 if unit == "dB" else 1.0, "threshold_source": THRESHOLD_VERSION,
        "advisory_only": False, "unavailable_reasons": ["INSUFFICIENT_SAMPLES", "NO_PROCESSED_COMPARISON"]
        + (["SAMPLING_RATE_TOO_LOW", "LOWPASS_TRUNCATES_LINE_BAND", "NON_POSITIVE_POWER"] if unit == "dB" else []),
    } for metric, label, definition, unit, minimum in (
        ("coverage_delta_pp", "覆盖率变化", "各自覆盖率相减，处理后减原始，分母均为原窗样本数。", "percentage_points", 1),
        ("processed_missing_ratio", "处理后缺失", "排除已标记拒收后的非有限样本数占全窗比例。", "ratio", 1),
        ("rms_uv", "均方根幅值", "有效样本均方根，不去均值；变化量为共同样本上处理后减原始。", "uV", 2),
        ("rejected_ratio", "拒收比例", "拒收区间并集与原始有限样本交集占全窗样本的比例。", "ratio", 1),
        ("ptp_delta_uv", "峰峰值变化", "在共同有效样本上计算处理后峰峰值减原始峰峰值。", "uV", 2),
        ("line_noise_delta_db", "工频变化", "采样率须大于 108 Hz；仅在共同完整 Welch 窗上计算处理后减原始。", "dB", 432),
    )),
    {
        "id": "effective_coverage_ratio",
        "name_zh": "有效样本覆盖率",
        "definition": "通道上有效样本（有限且未被拒收）的并集样本数除以原始选区总样本数；重叠拒收段仅计一次。",
        "unit": "ratio",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 1,
        "min_sfreq_hz": 1.0,
        "threshold_source": THRESHOLD_VERSION,
        "advisory_only": False,
        "unavailable_reasons": ["EMPTY_SELECTION"],
    },
    {
        "id": "missing_ratio",
        "name_zh": "缺失/非有限样本比例",
        "definition": "非有限样本（NaN/Inf/采集缺口）占选区总样本数的比例。",
        "unit": "ratio",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 1,
        "min_sfreq_hz": 1.0,
        "threshold_source": THRESHOLD_VERSION,
        "advisory_only": False,
        "unavailable_reasons": ["EMPTY_SELECTION"],
    },
    {
        "id": "flatline_ratio",
        "name_zh": "平直信号比例",
        "definition": "滚动子窗内标准差低于 0.5 µV 的有效子窗比例（提示电极脱落、饱和或恒定零值）。",
        "unit": "ratio",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 2,
        "min_sfreq_hz": 1.0,
        "threshold_source": f"{THRESHOLD_VERSION}:std<0.5uV",
        "advisory_only": False,
        "unavailable_reasons": ["INSUFFICIENT_SAMPLES"],
    },
    {
        "id": "peak_to_peak_uv",
        "name_zh": "峰峰值异常幅值",
        "definition": "各子窗内有效样本峰峰值（max-min，µV），超过 150 µV 标为异常提示。",
        "unit": "uV",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 2,
        "min_sfreq_hz": 1.0,
        "threshold_source": f"{THRESHOLD_VERSION}:ptp>150uV",
        "advisory_only": False,
        "unavailable_reasons": ["INSUFFICIENT_SAMPLES"],
    },
    {
        "id": "line_noise_50hz_db",
        "name_zh": "50 Hz 工频污染比",
        "definition": "采样率须大于 108 Hz，至少一个完整窗；默认 4s 窗 / 2s 步 Hann Welch 功率谱：10*log10(mean PSD[49-51 Hz] / mean PSD[46-48 U 52-54 Hz])。",
        "unit": "dB",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 432,
        "min_sfreq_hz": 108.0,
        "threshold_source": f"{THRESHOLD_VERSION}:warn>6dB,severe>12dB",
        "advisory_only": False,
        "unavailable_reasons": [
            "SAMPLING_RATE_TOO_LOW",
            "LOWPASS_TRUNCATES_LINE_BAND",
            "INSUFFICIENT_SAMPLES",
            "NON_POSITIVE_POWER",
        ],
    },
    {
        "id": "suspected_emg",
        "name_zh": "疑似肌电污染（提示）",
        "definition": "每导高频段（30–45 Hz）占 1–45 Hz 的功率比，采样率须大于 90 Hz，仅对连续有效片段估计，仅作参考，未做临床阈值校准且不自动剔除。",
        "unit": "ratio",
        "window_s": 2.0,
        "step_s": 1.0,
        "min_samples": 180,
        "min_sfreq_hz": 90.0,
        "threshold_source": f"{THRESHOLD_VERSION}:uncalibrated_advisory_ratio>0.35",
        "advisory_only": True,
        "unavailable_reasons": ["LOWPASS_TRUNCATES_BAND", "SAMPLING_RATE_TOO_LOW", "INSUFFICIENT_SAMPLES", "NON_POSITIVE_POWER"],
    },
    {
        "id": "suspected_eog",
        "name_zh": "疑似眼电污染（提示）",
        "definition": "每导低频（1–4 Hz）占 1–45 Hz 的功率比，采样率须大于 90 Hz，仅对连续有效片段估计；缺少独立 EOG 参考通道时仅作弱参考，不自动剔除。",
        "unit": "ratio",
        "window_s": 2.0,
        "step_s": 1.0,
        "min_samples": 180,
        "min_sfreq_hz": 90.0,
        "threshold_source": f"{THRESHOLD_VERSION}:uncalibrated_advisory_ratio>0.60",
        "advisory_only": True,
        "unavailable_reasons": ["LOWPASS_TRUNCATES_BAND", "SAMPLING_RATE_TOO_LOW", "INSUFFICIENT_SAMPLES", "NON_POSITIVE_POWER"],
    },
    {
        "id": "suspected_bridging",
        "name_zh": "疑似电极桥接（提示）",
        "definition": "原始通道最大绝对 Pearson 相关 ≥0.995；同时列出共同样本前后相关、差分标准差、持续窗比例与模板距离，不自动判为桥接。",
        "unit": "r",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 64,
        "min_sfreq_hz": 1.0,
        "threshold_source": f"{THRESHOLD_VERSION}:uncalibrated_advisory_r>0.995",
        "advisory_only": True,
        "unavailable_reasons": ["INSUFFICIENT_CHANNELS", "INSUFFICIENT_SAMPLES", "FLAT_SIGNAL"],
    },
)
