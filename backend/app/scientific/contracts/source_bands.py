"""Source-band declarations and canonical validation shared by transport and execution."""

from __future__ import annotations

from dataclasses import dataclass
import math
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
