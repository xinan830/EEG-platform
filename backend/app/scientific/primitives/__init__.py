"""Reusable signal-processing primitives."""

from .spectral import (
    SpectralEstimate,
    band_power,
    estimate_spectrogram,
    estimate_spectrogram_with_quality,
    estimate_welch_psd,
    preprocess_offline,
)
from .gateway import DEFAULT_SPECTRAL_GATEWAY, ScientificSpectralGateway, call_spectrum_estimator
from .fourier import RealFourierTransform, real_fft
from .block_filter import preprocess_blocks
from .inspection_filter import detrend_and_filter_for_inspection
from .welch_segment_cache import WelchSegmentCache
from .connectivity import (
    CONNECTIVITY_ALGORITHM_VERSION,
    NON_CORTICAL_CHANNEL_KEYS,
    ConnectivityUnavailableError,
    canonical_channel_key,
    compute_functional_connectivity,
)

__all__ = [
    "SpectralEstimate",
    "band_power",
    "estimate_spectrogram",
    "estimate_spectrogram_with_quality",
    "estimate_welch_psd",
    "preprocess_offline",
    "DEFAULT_SPECTRAL_GATEWAY",
    "ScientificSpectralGateway",
    "call_spectrum_estimator",
    "RealFourierTransform",
    "real_fft",
    "preprocess_blocks",
    "detrend_and_filter_for_inspection",
    "WelchSegmentCache",
    "CONNECTIVITY_ALGORITHM_VERSION",
    "NON_CORTICAL_CHANNEL_KEYS",
    "ConnectivityUnavailableError",
    "canonical_channel_key",
    "compute_functional_connectivity",
]
