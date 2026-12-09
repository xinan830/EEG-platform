"""Shared scientific quality gates."""

from .spectral import SpectralQualityGateError, WindowQuality, evaluate_spectral_window
from .sleep_staging import LOW_INPUT_STD_UV, low_sleep_input_amplitudes

__all__ = [
    "SpectralQualityGateError", "WindowQuality", "evaluate_spectral_window",
    "LOW_INPUT_STD_UV", "low_sleep_input_amplitudes",
]
