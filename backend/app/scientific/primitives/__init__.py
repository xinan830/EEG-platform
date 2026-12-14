"""Reusable signal-processing primitives."""

from .spectral import (
    SpectralEstimate,
    band_power,
    estimate_spectrogram,
    estimate_spectrogram_with_quality,
    estimate_welch_psd,
    preprocess_offline,
)
from .gateway import (
    DEFAULT_SPECTRAL_GATEWAY,
    ScientificSpectralGateway,
    call_spectrum_estimator,
    uses_default_annotated_gateway,
)
from .batch_spectral import BatchAnnotatedSpectra, estimate_annotated_spectra_batch
from .batch_strict_spectral import BatchStrictSpectra, estimate_strict_spectra_batch
from .annotated_spectral import _evaluate_segment_quality_batch, _evaluate_segments_batch
from .spectral import default_scientific_workers, _spectral_evidence
from .sleep_staging import (
    MIN_SLEEP_DURATION_S,
    MIN_SLEEP_EPOCHS,
    MIN_SLEEP_SFREQ_HZ,
    SLEEP_STAGING_ALGORITHM_VERSION,
    EngineRunner,
    SleepStagingUnavailableError,
    complete_sleep_epoch_extent,
    run_yasa_sleep_staging,
)
from .fourier import RealFourierTransform, real_fft
from .sleep_microstructure import STAGES as SLEEP_EVENT_STAGES, build_sleep_event_mask, run_yasa_sleep_events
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
from .microstates import (
    MICROSTATES_ALGORITHM_VERSION,
    MICROSTATES_LABEL_SEMANTICS,
    MICROSTATES_SMOOTHING_FACTOR,
    MicrostatesUnavailableError,
    compute_microstates,
)
from .specparam_decompose import (
    SPECPARAM_PANEL_ALGORITHM_VERSION,
    SpecparamDecompositionResult,
    SpecparamUnavailableError,
    compute_specparam_decomposition,
)

from .topomap_geometry import idw_geometry
from .specparam_topomap import build_exponent_topomap

__all__ = [
    "idw_geometry",
    "build_exponent_topomap",
    "SpectralEstimate",
    "band_power",
    "estimate_spectrogram",
    "estimate_spectrogram_with_quality",
    "estimate_welch_psd",
    "preprocess_offline",
    "DEFAULT_SPECTRAL_GATEWAY",
    "ScientificSpectralGateway",
    "call_spectrum_estimator",
    "uses_default_annotated_gateway",
    "BatchAnnotatedSpectra",
    "estimate_annotated_spectra_batch",
    "BatchStrictSpectra",
    "estimate_strict_spectra_batch",
    "default_scientific_workers",
    "_evaluate_segment_quality_batch",
    "_evaluate_segments_batch",
    "_spectral_evidence",
    "MIN_SLEEP_DURATION_S",
    "MIN_SLEEP_EPOCHS",
    "MIN_SLEEP_SFREQ_HZ",
    "SLEEP_STAGING_ALGORITHM_VERSION",
    "EngineRunner",
    "SleepStagingUnavailableError",
    "complete_sleep_epoch_extent",
    "run_yasa_sleep_staging",
    "SLEEP_EVENT_STAGES",
    "build_sleep_event_mask",
    "run_yasa_sleep_events",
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
    "MICROSTATES_ALGORITHM_VERSION",
    "MICROSTATES_LABEL_SEMANTICS",
    "MICROSTATES_SMOOTHING_FACTOR",
    "MicrostatesUnavailableError",
    "compute_microstates",
    "SPECPARAM_PANEL_ALGORITHM_VERSION",
    "SpecparamDecompositionResult",
    "SpecparamUnavailableError",
    "compute_specparam_decomposition",
]
