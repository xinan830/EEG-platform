"""Reusable signal-processing primitives."""

from .aperiodic import fit_aperiodic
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
    compute_sleep_statistics,
    resolve_packaged_classifier,
    run_yasa_sleep_staging,
)
from .entropy_map import (
    ENTROPY_MAP_ALGORITHM_VERSION, EntropyMetricSummary,
    build_entropy_topomap, compute_entropy_complexity_map,
)
from .fourier import RealFourierTransform, real_fft
from .sleep_microstructure import STAGES as SLEEP_EVENT_STAGES, build_sleep_event_mask, run_yasa_sleep_events, detect_valid_runs
from .block_filter import preprocess_blocks
from .gap_filter import filter_clean_segments
from .pac import PAC_ALGORITHM_VERSION, DEFAULT_PHASE_FREQS_HZ, DEFAULT_AMP_FREQS_HZ, PAC_N_PHASE_BINS, compute_pac_comodulogram
from .inspection_filter import detrend_and_filter_for_inspection
from .sample_intervals import merge_bad_intervals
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
from .automatic_mri import fit_display
from .mri_registration import TEMPLATE_SHA256 as MRI_TEMPLATE_SHA256
from .source_localization_gate import (
    SOURCE_LOCALIZATION_GATE_VERSION,
    TEMPLATE_BOUNDARY_NOTICE,
    TEMPLATE_VALIDATED_NOTICE,
    get_cached_source_model_gate_status,
    inspect_offline_source_model_assets,
    invalidate_source_model_gate_cache,
)
from .source_geometry import (
    DISPLAY_FSAVERAGE_MODEL_ID,
    DISPLAY_VERTEX_MAPPING_ID,
    EXPECTED_HEMI_VERTICES,
    EXPECTED_TOTAL_VERTICES,
    STANDARD_19_EEG_CHANNELS,
    validate_display_surface_compatibility,
    validate_source_model_geometry,
)
from .source_lobes import source_lobe_rms
from .individual_source import (
    build_individual_operator, model_directory as individual_model_directory, verify_bundle as verify_individual_bundle,
)
from .source_forward_inverse import (
    DEFAULT_DEPTH,
    DEFAULT_LOOSE,
    DEFAULT_SNR,
    MIN_CORTICAL_CHANNELS,
    SOURCE_LOCALIZATION_ALGORITHM_VERSION,
    SOURCE_LOCALIZATION_METHOD,
    SOURCE_LOCALIZATION_UNIT,
    SOURCE_MODEL_ID,
    SourceEstimateResult,
    SourceLocalizationUnavailableError,
    build_average_reference_projector,
    build_template_forward_operator,
    canonicalize_template_sensor_name,
    clear_source_operator_caches,
    resolve_template_channels,
    solve_template_sloreta,
    source_model_manifest_sha256,
)
from .source_model_approval import APPROVED_DISPLAY_SURFACE_SHA256

from .comparison_math import (
    align_canonical_channels,
    compare_connectivity_matrices,
    compare_psd_arrays,
    compare_rbp_arrays,
    compare_source_localization_results,
    compare_specparam_results,
)
from .multi_window_stats import (
    check_windows_non_overlapping,
    compare_condition_summaries,
    summarize_condition_windows,
)
from .quality_comparison import bridge_evidence, correlation as quality_correlation, quality_preview
from .signal_quality import (
    compute_union_mask,
    SIGNAL_QUALITY_ALGORITHM_VERSION,
    SIGNAL_QUALITY_METRIC_DICTIONARY,
    THRESHOLD_VERSION,
    detect_suspected_bridging,
    evaluate_channel_quality,
)
from .source_window import build_padded_valid_mask, build_window_artifact_mask, compute_band_quality_policy
from .source_gate_execution_scope import (
    reuse_source_gate_for_batches,
)
from .source_localization_gate import (
    _fast_asset_signature as source_asset_signature,
)

__all__ = [
    "build_padded_valid_mask", "build_window_artifact_mask", "compute_band_quality_policy",
    "align_canonical_channels",
    "compare_connectivity_matrices",
    "compare_psd_arrays",
    "compare_rbp_arrays",
    "compare_source_localization_results",
    "compare_specparam_results",
    "check_windows_non_overlapping",
    "compare_condition_summaries",
    "summarize_condition_windows",
    "SIGNAL_QUALITY_ALGORITHM_VERSION",
    "SIGNAL_QUALITY_METRIC_DICTIONARY",
    "THRESHOLD_VERSION",
    "bridge_evidence",
    "quality_correlation",
    "quality_preview",
    "compute_union_mask",
    "detect_suspected_bridging",
    "evaluate_channel_quality",
    "reuse_source_gate_for_batches",
    "source_asset_signature",
    "build_individual_operator", "individual_model_directory", "verify_individual_bundle",
    "PAC_ALGORITHM_VERSION", "DEFAULT_PHASE_FREQS_HZ", "DEFAULT_AMP_FREQS_HZ", "PAC_N_PHASE_BINS", "compute_pac_comodulogram",
    "idw_geometry",
    "build_exponent_topomap",
    "SpectralEstimate",
    "band_power", "fit_aperiodic",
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
    "resolve_packaged_classifier",
    "SLEEP_EVENT_STAGES",
    "build_sleep_event_mask",
    "run_yasa_sleep_events", "detect_valid_runs", "compute_sleep_statistics",
    "ENTROPY_MAP_ALGORITHM_VERSION",
    "EntropyMetricSummary",
    "build_entropy_topomap",
    "compute_entropy_complexity_map",
    "RealFourierTransform",
    "real_fft",
    "preprocess_blocks",
    "filter_clean_segments",
    "detrend_and_filter_for_inspection",
    "merge_bad_intervals",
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
    "SOURCE_LOCALIZATION_GATE_VERSION",
    "MRI_TEMPLATE_SHA256",
    "fit_display",
    "TEMPLATE_BOUNDARY_NOTICE",
    "TEMPLATE_VALIDATED_NOTICE",
    "get_cached_source_model_gate_status",
    "inspect_offline_source_model_assets",
    "invalidate_source_model_gate_cache",
    "DISPLAY_FSAVERAGE_MODEL_ID",
    "DISPLAY_VERTEX_MAPPING_ID",
    "EXPECTED_HEMI_VERTICES",
    "EXPECTED_TOTAL_VERTICES",
    "STANDARD_19_EEG_CHANNELS",
    "validate_display_surface_compatibility",
    "validate_source_model_geometry",
    "DEFAULT_DEPTH",
    "DEFAULT_LOOSE",
    "DEFAULT_SNR",
    "MIN_CORTICAL_CHANNELS",
    "SOURCE_LOCALIZATION_ALGORITHM_VERSION",
    "SOURCE_LOCALIZATION_METHOD",
    "SOURCE_LOCALIZATION_UNIT",
    "SOURCE_MODEL_ID",
    "SourceEstimateResult",
    "SourceLocalizationUnavailableError",
    "APPROVED_DISPLAY_SURFACE_SHA256",
    "build_average_reference_projector",
    "build_template_forward_operator",
    "canonicalize_template_sensor_name",
    "clear_source_operator_caches",
    "resolve_template_channels",
    "source_lobe_rms",
    "solve_template_sloreta",
    "source_model_manifest_sha256",
    "build_spikenet2_37_montage",
    "acquisition_reference_issue",
    "inspect_spikenet2_model",
    "plan_spikenet2_grid_windows",
    "preprocess_spikenet2_window",
    "reset_spikenet2_runtime_cache",
    "resolve_spikenet2_19_channels",
    "resolve_spikenet2_model_dir",
    "SpikeNet2OnnxEngine",
    "volts_to_microvolts_once",
    "SpikeNet2MergedCandidate",
    "SpikeNet2ScoredWindow",
    "compute_valid_coverage_seconds",
    "extract_aligned_128hz_windows_from_clean_run",
    "generate_spikenet2_candidates",
    "sleep_distribution",
    "resample_filter_half_raw_samples",
    "resample_filter_margin_raw_samples",
    "resolve_spikenet2_resample_ratio",
]

from .spikenet2_input import (
    acquisition_reference_issue,
    build_spikenet2_37_montage,
    plan_spikenet2_grid_windows,
    preprocess_spikenet2_window,
    resolve_spikenet2_19_channels,
    volts_to_microvolts_once,
)
from .spikenet2_events import (
    SpikeNet2MergedCandidate,
    SpikeNet2ScoredWindow,
    compute_valid_coverage_seconds,
    generate_spikenet2_candidates,
    sleep_distribution,
)
from .spikenet2_resampling import (
    extract_aligned_128hz_windows_from_clean_run,
    resample_filter_half_raw_samples,
    resample_filter_margin_raw_samples,
    resolve_spikenet2_resample_ratio,
)
from .spikenet2_runtime import (
    SpikeNet2OnnxEngine,
    inspect_spikenet2_model,
    reset_spikenet2_runtime_cache,
    resolve_spikenet2_model_dir,
)
