"""Typed gateway for service-level access to scientific primitives."""

from __future__ import annotations

from typing import Any

import numpy as np

from .spectral import (
    SpectralEstimate,
    band_power,
    estimate_spectrogram_with_quality,
    estimate_welch_psd,
    preprocess_offline,
)
from .fourier import RealFourierTransform, real_fft


class ScientificSpectralGateway:
    """Stable service boundary; numerical ownership remains in ``spectral``."""

    def preprocess(
        self,
        data: np.ndarray,
        sfreq_hz: float,
        *,
        low_hz: float | None = None,
        high_hz: float | None = None,
        notch_hz: float | None = None,
        notch_q: float = 30.0,
    ) -> np.ndarray:
        return preprocess_offline(
            data, sfreq_hz, low_hz=low_hz, high_hz=high_hz,
            notch_hz=notch_hz, notch_q=notch_q,
        )

    def welch(
        self,
        data: np.ndarray,
        sfreq_hz: float,
        *,
        low_hz: float | None = None,
        high_hz: float | None = None,
        include_segments: bool = False,
    ) -> SpectralEstimate:
        return estimate_welch_psd(
            data, sfreq_hz, low_hz=low_hz, high_hz=high_hz,
            include_segments=include_segments,
        )

    def spectrogram(self, data: np.ndarray, sfreq_hz: float, *, low_hz: float = 1.0, high_hz: float = 30.0) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[dict[str, Any]]]:
        return estimate_spectrogram_with_quality(data, sfreq_hz, low_hz=low_hz, high_hz=high_hz)

    def welch_annotated_channels(
        self,
        data: np.ndarray,
        sfreq_hz: float,
        *,
        low_hz: float,
        high_hz: float,
        segment_cache: Any = None,
        source_key: tuple[int, tuple[str, ...]] | None = None,
        window_start_sample: int | None = None,
    ) -> SpectralEstimate:
        """Keep independent channel measurements with artifact evidence."""
        from .annotated_spectral import estimate_annotated_channel_psd
        return estimate_annotated_channel_psd(
            data, sfreq_hz, low_hz=low_hz, high_hz=high_hz,
            segment_cache=segment_cache, source_key=source_key,
            window_start_sample=window_start_sample,
        )

    def integrate_band(self, frequencies_hz: np.ndarray, values: np.ndarray, low_hz: float, high_hz: float) -> np.ndarray | float:
        return band_power(frequencies_hz, values, low_hz, high_hz)

    def fourier(
        self,
        values: np.ndarray,
        sampling_rate_hz: float,
        *,
        start_sample: int = 0,
        transform_length: int | None = None,
    ) -> RealFourierTransform:
        """Expose the canonical FFT without moving science into services."""
        return real_fft(
            values,
            sampling_rate_hz,
            start_sample=start_sample,
            transform_length=transform_length,
        )


DEFAULT_SPECTRAL_GATEWAY = ScientificSpectralGateway()
_DEFAULT_WELCH_ANNOTATED_CHANNELS = ScientificSpectralGateway.welch_annotated_channels


def uses_default_annotated_gateway(gateway: Any) -> bool:
    """Batch paths may bypass only the unchanged canonical annotated estimator."""
    return (
        type(gateway).welch_annotated_channels is _DEFAULT_WELCH_ANNOTATED_CHANNELS
        and "welch_annotated_channels" not in getattr(gateway, "__dict__", {})
    )


def call_spectrum_estimator(
    gateway: Any,
    window: np.ndarray,
    sfreq_hz: float,
    *,
    low_hz: float,
    high_hz: float,
    quality_policy: str,
    include_welch_segments: bool = False,
    segment_cache: Any = None,
    source_array: np.ndarray | None = None,
    channel_names: tuple[str, ...] | list[str] = (),
    window_start_sample: int | None = None,
) -> SpectralEstimate:
    """Invoke gateway Welch estimator, forwarding segment cache only on unpatched gateways."""
    if include_welch_segments and quality_policy == "strict":
        return gateway.welch(window, sfreq_hz, low_hz=low_hz, high_hz=high_hz, include_segments=True)
    if quality_policy != "per_channel_annotation":
        return gateway.welch(window, sfreq_hz, low_hz=low_hz, high_hz=high_hz)
    if uses_default_annotated_gateway(gateway) and segment_cache is not None and source_array is not None and window_start_sample is not None:
        source_id = segment_cache.pin_source(source_array)
        return gateway.welch_annotated_channels(
            window, sfreq_hz, low_hz=low_hz, high_hz=high_hz,
            segment_cache=segment_cache,
            source_key=(source_id, tuple(channel_names)),
            window_start_sample=window_start_sample,
        )
    return gateway.welch_annotated_channels(window, sfreq_hz, low_hz=low_hz, high_hz=high_hz)


__all__ = [
    "DEFAULT_SPECTRAL_GATEWAY", "ScientificSpectralGateway",
    "call_spectrum_estimator", "uses_default_annotated_gateway",
]
