using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record EnvelopeCapAnalyzeRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("end_s")] double? EndSeconds = null,
    [property: JsonPropertyName("band")] string Band = "alpha",
    [property: JsonPropertyName("envelope_bin_ms")] double EnvelopeBinMs = 100.0,
    [property: JsonPropertyName("standardize_mode")] string StandardizeMode = "channel_zscore",
    [property: JsonPropertyName("frame_selection_mode")] string FrameSelectionMode = "all_valid",
    [property: JsonPropertyName("gfp_quantile")] double GfpQuantile = 0.80,
    [property: JsonPropertyName("state_count")] int StateCount = 4,
    [property: JsonPropertyName("random_seed")] int RandomSeed = 42,
    [property: JsonPropertyName("repeat_count")] int RepeatCount = 5,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record EnvelopeCapBinRowDto(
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
    [property: JsonPropertyName("gfp_uv")] double? GfpUv);

public sealed record EnvelopeCapTopomapPointDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("x")] double X,
    [property: JsonPropertyName("y")] double Y,
    [property: JsonPropertyName("value")] double Value);

public sealed record EnvelopeCapTopomapDto(
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("spatial_coverage_ratio")] double SpatialCoverageRatio,
    [property: JsonPropertyName("min_value")] double MinValue,
    [property: JsonPropertyName("max_value")] double MaxValue,
    [property: JsonPropertyName("mean_value")] double MeanValue,
    [property: JsonPropertyName("points")] IReadOnlyList<EnvelopeCapTopomapPointDto> Points,
    [property: JsonPropertyName("grid_width")] int GridWidth,
    [property: JsonPropertyName("grid_height")] int GridHeight,
    [property: JsonPropertyName("grid_values")] IReadOnlyList<IReadOnlyList<double?>> GridValues);

public sealed record EnvelopeCapStateSummaryDto(
    [property: JsonPropertyName("state_id")] int StateId,
    [property: JsonPropertyName("state_label")] string StateLabel,
    [property: JsonPropertyName("bin_count")] int BinCount,
    [property: JsonPropertyName("occupancy")] double Occupancy,
    [property: JsonPropertyName("run_count")] int RunCount,
    [property: JsonPropertyName("occurrence_per_valid_min")] double OccurrencePerValidMin,
    [property: JsonPropertyName("mean_duration_s")] double MeanDurationSeconds,
    [property: JsonPropertyName("mean_envelope_uv")] double MeanEnvelopeUv,
    [property: JsonPropertyName("max_envelope_uv")] double MaxEnvelopeUv,
    [property: JsonPropertyName("pattern_uv")] IReadOnlyList<double> PatternUv,
    [property: JsonPropertyName("pattern_z")] IReadOnlyList<double?> PatternZ,
    [property: JsonPropertyName("topomap")] EnvelopeCapTopomapDto Topomap);

public sealed record EnvelopeCapTransitionRowDto(
    [property: JsonPropertyName("from_state_id")] int FromStateId,
    [property: JsonPropertyName("from_state_label")] string FromStateLabel,
    [property: JsonPropertyName("outgoing_count")] int OutgoingCount,
    [property: JsonPropertyName("probabilities")] IReadOnlyList<double>? Probabilities,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason);

public sealed record EnvelopeCapSilhouetteCandidateDto(
    [property: JsonPropertyName("state_count")] int StateCount,
    [property: JsonPropertyName("silhouette_score")] double SilhouetteScore,
    [property: JsonPropertyName("sample_size")] int SampleSize);

public sealed record EnvelopeCapStabilityDto(
    [property: JsonPropertyName("repeat_count")] int RepeatCount,
    [property: JsonPropertyName("seeds")] IReadOnlyList<int> Seeds,
    [property: JsonPropertyName("ari_values")] IReadOnlyList<double> AriValues,
    [property: JsonPropertyName("mean_ari")] double MeanAri,
    [property: JsonPropertyName("min_ari")] double MinAri);

public sealed record EnvelopeCapAnalyzeResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("implementation_version")] string ImplementationVersion,
    [property: JsonPropertyName("band")] string Band,
    [property: JsonPropertyName("band_label")] string BandLabel,
    [property: JsonPropertyName("band_range_hz")] IReadOnlyList<double> BandRangeHz,
    [property: JsonPropertyName("envelope_unit")] string EnvelopeUnit,
    [property: JsonPropertyName("sfreq_hz")] double SfreqHz,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_end_s")] double RequestedEndSeconds,
    [property: JsonPropertyName("actual_start_s")] double ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double ActualEndSeconds,
    [property: JsonPropertyName("envelope_bin_ms")] double EnvelopeBinMs,
    [property: JsonPropertyName("effective_bin_s")] double EffectiveBinSeconds,
    [property: JsonPropertyName("bin_samples")] int BinSamples,
    [property: JsonPropertyName("edge_trim_samples")] int EdgeTrimSamples,
    [property: JsonPropertyName("edge_trim_s")] double EdgeTrimSeconds,
    [property: JsonPropertyName("standardize_mode")] string StandardizeMode,
    [property: JsonPropertyName("frame_selection_mode")] string FrameSelectionMode,
    [property: JsonPropertyName("gfp_quantile")] double? GfpQuantile,
    [property: JsonPropertyName("gfp_threshold_uv")] double? GfpThresholdUv,
    [property: JsonPropertyName("state_count")] int StateCount,
    [property: JsonPropertyName("excluded_constant_channel_count")] int ExcludedConstantChannelCount,
    [property: JsonPropertyName("random_seed")] int RandomSeed,
    [property: JsonPropertyName("repeat_count")] int RepeatCount,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("total_bin_count")] int TotalBinCount,
    [property: JsonPropertyName("valid_bin_count")] int ValidBinCount,
    [property: JsonPropertyName("unavailable_bin_count")] int UnavailableBinCount,
    [property: JsonPropertyName("valid_duration_s")] double ValidDurationSeconds,
    [property: JsonPropertyName("coverage_ratio")] double CoverageRatio,
    [property: JsonPropertyName("topomap_available")] bool TopomapAvailable,
    [property: JsonPropertyName("topomap_unavailable_reason")] string? TopomapUnavailableReason,
    [property: JsonPropertyName("states")] IReadOnlyList<EnvelopeCapStateSummaryDto> States,
    [property: JsonPropertyName("bins")] IReadOnlyList<EnvelopeCapBinRowDto> Bins,
    [property: JsonPropertyName("transition_matrix")] IReadOnlyList<EnvelopeCapTransitionRowDto> TransitionMatrix,
    [property: JsonPropertyName("silhouette_candidates")] IReadOnlyList<EnvelopeCapSilhouetteCandidateDto> SilhouetteCandidates,
    [property: JsonPropertyName("stability")] EnvelopeCapStabilityDto Stability,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
