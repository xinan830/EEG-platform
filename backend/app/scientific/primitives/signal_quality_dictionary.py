"""Metric dictionary and threshold constants for EEG Signal Quality Assessment Center (G2)."""

from __future__ import annotations

from typing import Any

SIGNAL_QUALITY_ALGORITHM_VERSION = "signal-quality-v2"
THRESHOLD_VERSION = "sq-thresholds-v1-uncalibrated-engineering"

FLATLINE_STD_THRESHOLD_UV = 0.5
PTP_ANOMALY_THRESHOLD_UV = 150.0
LINE_NOISE_WARNING_DB = 6.0
LINE_NOISE_SEVERE_DB = 12.0
BRIDGING_CORR_THRESHOLD = 0.995
EMG_HIGH_FREQ_RATIO_THRESHOLD = 0.35
EOG_DELTA_RATIO_THRESHOLD = 0.60

SIGNAL_QUALITY_METRIC_DICTIONARY: tuple[dict[str, Any], ...] = (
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
        "min_samples": 16,
        "min_sfreq_hz": 10.0,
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
        "min_samples": 8,
        "min_sfreq_hz": 10.0,
        "threshold_source": f"{THRESHOLD_VERSION}:ptp>150uV",
        "advisory_only": False,
        "unavailable_reasons": ["INSUFFICIENT_SAMPLES"],
    },
    {
        "id": "line_noise_50hz_db",
        "name_zh": "50 Hz 工频污染比",
        "definition": "固定 4s 窗 / 2s 步 Hann Welch 功率谱：10*log10(mean PSD[49-51 Hz] / mean PSD[46-48 U 52-54 Hz])。",
        "unit": "dB",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 400,
        "min_sfreq_hz": 110.0,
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
        "definition": "每导高频段（30–45 Hz）占 1–45 Hz 的功率比，仅对连续有效片段估计，仅作参考，未做临床阈值校准且不自动剔除。",
        "unit": "ratio",
        "window_s": 2.0,
        "step_s": 1.0,
        "min_samples": 200,
        "min_sfreq_hz": 100.0,
        "threshold_source": f"{THRESHOLD_VERSION}:uncalibrated_advisory_ratio>0.35",
        "advisory_only": True,
        "unavailable_reasons": ["LOWPASS_TRUNCATES_BAND", "SAMPLING_RATE_TOO_LOW", "INSUFFICIENT_SAMPLES", "NON_POSITIVE_POWER"],
    },
    {
        "id": "suspected_eog",
        "name_zh": "疑似眼电污染（提示）",
        "definition": "每导低频（1–4 Hz）占 1–45 Hz 的功率比，仅对连续有效片段估计；缺少独立 EOG 参考通道时仅作弱参考，不自动剔除。",
        "unit": "ratio",
        "window_s": 2.0,
        "step_s": 1.0,
        "min_samples": 200,
        "min_sfreq_hz": 100.0,
        "threshold_source": f"{THRESHOLD_VERSION}:uncalibrated_advisory_ratio>0.60",
        "advisory_only": True,
        "unavailable_reasons": ["LOWPASS_TRUNCATES_BAND", "SAMPLING_RATE_TOO_LOW", "INSUFFICIENT_SAMPLES", "NON_POSITIVE_POWER"],
    },
    {
        "id": "suspected_bridging",
        "name_zh": "疑似电极桥接（提示）",
        "definition": "跨通道皮尔逊相关系数 > 0.995 提示可能存在导电膏桥接；未经空间距离校准，需人工核查。",
        "unit": "r",
        "window_s": 4.0,
        "step_s": 2.0,
        "min_samples": 200,
        "min_sfreq_hz": 20.0,
        "threshold_source": f"{THRESHOLD_VERSION}:uncalibrated_advisory_r>0.995",
        "advisory_only": True,
        "unavailable_reasons": ["INSUFFICIENT_CHANNELS", "INSUFFICIENT_SAMPLES"],
    },
)
