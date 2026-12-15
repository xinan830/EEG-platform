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
from .entropy_map import (
    ENTROPY_MAP_ALGORITHM_VERSION, EntropyMetricSummary,
    build_entropy_topomap, compute_entropy_complexity_map,
)
from .fourier import RealFourierTransform, real_fft
from .sleep_microstructure import STAGES as SLEEP_EVENT_STAGES, build_sleep_event_mask, run_yasa_sleep_events
from .block_filter import preprocess_blocks
from .gap_filter import filter_clean_segments
from .pac import PAC_ALGORITHM_VERSION, DEFAULT_PHASE_FREQS_HZ, DEFAULT_AMP_FREQS_HZ, PAC_N_PHASE_BINS, compute_pac_comodulogram
from .inspection_filter import detrend_and_filter_for_inspection
from .welch_segment_cache import WelchSegmentCache
from .connectivity import (
    BAND_LABELS,
    BAND_RANGES_HZ,
    CONNECTIVITY_ALGORITHM_VERSION,
    METRIC_LABELS,
    MIN_CLEAN_EPOCHS,
    NON_CORTICAL_CHANNEL_KEYS,
    ConnectivityUnavailableError,
    canonical_channel_key,
    compute_functional_connectivity,
)
from .dynamic_connectivity_windows import (
    DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
    MAX_DYNAMIC_WINDOWS,
    SampleGridSpec,
    WindowConnectivityRecord,
    extract_windowed_connectivity,
    generate_sample_grid,
    min_window_duration_for_band,
)
from .dynamic_connectivity_clustering import (
    DynamicClusteringResult,
    StateSummaryResult,
    TransitionRowResult,
    cluster_connectivity_states,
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
from .envelope_features import (
    ENVELOPE_CAP_ALGORITHM_VERSION,
    MAX_ENVELOPE_BINS,
    MIN_ENVELOPE_CHANNELS,
    EnvelopeBinGridSpec,
    EnvelopeBinRecord,
    EnvelopeCapUnavailableError,
    EnvelopeFeatureSet,
    extract_band_envelope_bins,
    generate_envelope_bin_grid,
    validate_envelope_band_and_filter,
)
from .envelope_cap_clustering import (
    EnvelopeCapClusteringResult,
    EnvelopeCapStateResult,
    EnvelopeCapTransitionResult,
    TopomapGeometryContext,
    cluster_envelope_cap,
    prepare_envelope_topomap_geometry,
    render_envelope_state_topomap,
)
from .gaussian_hmm import (
    GAUSSIAN_HMM_ALGORITHM_VERSION,
    GAUSSIAN_HMM_MODEL_FAMILY,
    HMMLEARN_VERSION,
    GaussianHmmFitResult,
    GaussianHmmUnavailableError,
    HmmStateResult,
    HmmTransitionResult,
    fit_gaussian_hmm,
    hmm_parameter_count,
)

__all__ = [
    "PAC_ALGORITHM_VERSION", "DEFAULT_PHASE_FREQS_HZ", "DEFAULT_AMP_FREQS_HZ", "PAC_N_PHASE_BINS", "compute_pac_comodulogram",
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
    "ENTROPY_MAP_ALGORITHM_VERSION",
    "EntropyMetricSummary",
    "build_entropy_topomap",
    "compute_entropy_complexity_map",
    "RealFourierTransform",
    "real_fft",
    "preprocess_blocks",
    "filter_clean_segments",
    "detrend_and_filter_for_inspection",
    "WelchSegmentCache",
    "BAND_LABELS",
    "BAND_RANGES_HZ",
    "CONNECTIVITY_ALGORITHM_VERSION",
    "METRIC_LABELS",
    "MIN_CLEAN_EPOCHS",
    "NON_CORTICAL_CHANNEL_KEYS",
    "ConnectivityUnavailableError",
    "canonical_channel_key",
    "compute_functional_connectivity",
    "DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION",
    "MAX_DYNAMIC_WINDOWS",
    "SampleGridSpec",
    "WindowConnectivityRecord",
    "extract_windowed_connectivity",
    "generate_sample_grid",
    "min_window_duration_for_band",
    "DynamicClusteringResult",
    "StateSummaryResult",
    "TransitionRowResult",
    "cluster_connectivity_states",
    "MICROSTATES_ALGORITHM_VERSION",
    "MICROSTATES_LABEL_SEMANTICS",
    "MICROSTATES_SMOOTHING_FACTOR",
    "MicrostatesUnavailableError",
    "compute_microstates",
    "SPECPARAM_PANEL_ALGORITHM_VERSION",
    "SpecparamDecompositionResult",
    "SpecparamUnavailableError",
    "compute_specparam_decomposition",
    "ENVELOPE_CAP_ALGORITHM_VERSION",
    "MAX_ENVELOPE_BINS",
    "MIN_ENVELOPE_CHANNELS",
    "EnvelopeBinGridSpec",
    "EnvelopeBinRecord",
    "EnvelopeCapUnavailableError",
    "EnvelopeFeatureSet",
    "extract_band_envelope_bins",
    "generate_envelope_bin_grid",
    "validate_envelope_band_and_filter",
    "EnvelopeCapClusteringResult",
    "EnvelopeCapStateResult",
    "EnvelopeCapTransitionResult",
    "TopomapGeometryContext",
    "cluster_envelope_cap",
    "prepare_envelope_topomap_geometry",
    "render_envelope_state_topomap",
    "GAUSSIAN_HMM_ALGORITHM_VERSION",
    "GAUSSIAN_HMM_MODEL_FAMILY",
    "HMMLEARN_VERSION",
    "GaussianHmmFitResult",
    "GaussianHmmUnavailableError",
    "HmmStateResult",
    "HmmTransitionResult",
    "fit_gaussian_hmm",
    "hmm_parameter_count",
]
