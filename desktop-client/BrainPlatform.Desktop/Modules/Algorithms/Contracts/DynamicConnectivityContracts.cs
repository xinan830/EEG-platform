using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record DynamicConnectivityStatesRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("end_s")] double? EndSeconds = null,
    [property: JsonPropertyName("metric")] string Metric = "wpli",
    [property: JsonPropertyName("band")] string Band = "alpha",
    [property: JsonPropertyName("window_s")] double WindowSeconds = 10.0,
    [property: JsonPropertyName("step_s")] double StepSeconds = 5.0,
    [property: JsonPropertyName("state_count")] int StateCount = 4,
    [property: JsonPropertyName("standardize_edges")] bool StandardizeEdges = false,
    [property: JsonPropertyName("random_seed")] int RandomSeed = 42,
    [property: JsonPropertyName("repeat_count")] int RepeatCount = 5,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record DynamicConnectivityWindowRowDto(
    [property: JsonPropertyName("grid_index")] int GridIndex,
    [property: JsonPropertyName("start_sample")] int StartSample,
    [property: JsonPropertyName("end_sample")] int EndSample,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("center_s")] double CenterSeconds,
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("state_id")] int? StateId,
    [property: JsonPropertyName("state_label")] string? StateLabel,
    [property: JsonPropertyName("mean_strength")] double? MeanStrength,
    [property: JsonPropertyName("clean_epoch_count")] int? CleanEpochCount,
    [property: JsonPropertyName("epoch_count")] int? EpochCount);

public sealed record DynamicConnectivityStateSummaryDto(
    [property: JsonPropertyName("state_id")] int StateId,
    [property: JsonPropertyName("state_label")] string StateLabel,
    [property: JsonPropertyName("window_count")] int WindowCount,
    [property: JsonPropertyName("occupancy")] double Occupancy,
    [property: JsonPropertyName("run_count")] int RunCount,
    [property: JsonPropertyName("occurrence_per_valid_min")] double OccurrencePerValidMin,
    [property: JsonPropertyName("mean_duration_s")] double MeanDurationSeconds,
    [property: JsonPropertyName("mean_strength")] double MeanStrength,
    [property: JsonPropertyName("max_strength")] double MaxStrength,
    [property: JsonPropertyName("mean_matrix")] IReadOnlyList<IReadOnlyList<double>> MeanMatrix);

public sealed record DynamicConnectivityTransitionRowDto(
    [property: JsonPropertyName("from_state_id")] int FromStateId,
    [property: JsonPropertyName("from_state_label")] string FromStateLabel,
    [property: JsonPropertyName("outgoing_count")] int OutgoingCount,
    [property: JsonPropertyName("probabilities")] IReadOnlyList<double>? Probabilities,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason);

public sealed record DynamicConnectivitySilhouetteCandidateDto(
    [property: JsonPropertyName("state_count")] int StateCount,
    [property: JsonPropertyName("silhouette_score")] double SilhouetteScore,
    [property: JsonPropertyName("sample_size")] int SampleSize);

public sealed record DynamicConnectivityStabilityDto(
    [property: JsonPropertyName("repeat_count")] int RepeatCount,
    [property: JsonPropertyName("seeds")] IReadOnlyList<int> Seeds,
    [property: JsonPropertyName("ari_values")] IReadOnlyList<double> AriValues,
    [property: JsonPropertyName("mean_ari")] double MeanAri,
    [property: JsonPropertyName("min_ari")] double MinAri);

public sealed record DynamicConnectivityStatesResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("implementation_version")] string ImplementationVersion,
    [property: JsonPropertyName("metric")] string Metric,
    [property: JsonPropertyName("metric_label")] string MetricLabel,
    [property: JsonPropertyName("band")] string Band,
    [property: JsonPropertyName("band_label")] string BandLabel,
    [property: JsonPropertyName("band_range_hz")] IReadOnlyList<double> BandRangeHz,
    [property: JsonPropertyName("edge_weight_unit")] string EdgeWeightUnit,
    [property: JsonPropertyName("sfreq_hz")] double SfreqHz,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_end_s")] double RequestedEndSeconds,
    [property: JsonPropertyName("actual_start_s")] double ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double ActualEndSeconds,
    [property: JsonPropertyName("window_s")] double WindowSeconds,
    [property: JsonPropertyName("step_s")] double StepSeconds,
    [property: JsonPropertyName("effective_window_s")] double EffectiveWindowSeconds,
    [property: JsonPropertyName("effective_step_s")] double EffectiveStepSeconds,
    [property: JsonPropertyName("window_samples")] int WindowSamples,
    [property: JsonPropertyName("step_samples")] int StepSamples,
    [property: JsonPropertyName("state_count")] int StateCount,
    [property: JsonPropertyName("standardize_edges")] bool StandardizeEdges,
    [property: JsonPropertyName("excluded_constant_edge_count")] int ExcludedConstantEdgeCount,
    [property: JsonPropertyName("random_seed")] int RandomSeed,
    [property: JsonPropertyName("repeat_count")] int RepeatCount,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("total_window_count")] int TotalWindowCount,
    [property: JsonPropertyName("valid_window_count")] int ValidWindowCount,
    [property: JsonPropertyName("unavailable_window_count")] int UnavailableWindowCount,
    [property: JsonPropertyName("valid_duration_s")] double ValidDurationSeconds,
    [property: JsonPropertyName("coverage_ratio")] double CoverageRatio,
    [property: JsonPropertyName("states")] IReadOnlyList<DynamicConnectivityStateSummaryDto> States,
    [property: JsonPropertyName("windows")] IReadOnlyList<DynamicConnectivityWindowRowDto> Windows,
    [property: JsonPropertyName("transition_matrix")] IReadOnlyList<DynamicConnectivityTransitionRowDto> TransitionMatrix,
    [property: JsonPropertyName("silhouette_candidates")] IReadOnlyList<DynamicConnectivitySilhouetteCandidateDto> SilhouetteCandidates,
    [property: JsonPropertyName("stability")] DynamicConnectivityStabilityDto Stability,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
