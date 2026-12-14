using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record EntropyAnalyzeRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("window_s")] double WindowSeconds = 60.0,
    [property: JsonPropertyName("segment_window_s")] double SegmentWindowSeconds = 10.0,
    [property: JsonPropertyName("segment_step_s")] double SegmentStepSeconds = 5.0,
    [property: JsonPropertyName("min_valid_windows")] int MinValidWindows = 3,
    [property: JsonPropertyName("perm_order")] int PermOrder = 3,
    [property: JsonPropertyName("perm_delay")] int PermDelay = 1,
    [property: JsonPropertyName("spectral_low_hz")] double SpectralLowHz = 1.0,
    [property: JsonPropertyName("spectral_high_hz")] double SpectralHighHz = 40.0,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record EntropyMetricSummaryDto(
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("quality_status")] string QualityStatus,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("valid_window_count")] int ValidWindowCount,
    [property: JsonPropertyName("total_window_count")] int TotalWindowCount,
    [property: JsonPropertyName("median")] double? Median,
    [property: JsonPropertyName("q25")] double? Q25,
    [property: JsonPropertyName("q75")] double? Q75,
    [property: JsonPropertyName("iqr")] double? Iqr,
    [property: JsonPropertyName("min_value")] double? MinValue,
    [property: JsonPropertyName("max_value")] double? MaxValue);

public sealed record EntropyChannelResultDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("permutation_entropy")] EntropyMetricSummaryDto PermutationEntropy,
    [property: JsonPropertyName("spectral_entropy")] EntropyMetricSummaryDto SpectralEntropy);

public sealed record EntropyTopomapPointDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("x")] double X,
    [property: JsonPropertyName("y")] double Y,
    [property: JsonPropertyName("value")] double Value);

public sealed record EntropyTopomapDto(
    [property: JsonPropertyName("metric")] string Metric,
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("spatial_coverage_ratio")] double? SpatialCoverageRatio,
    [property: JsonPropertyName("min_value")] double? MinValue,
    [property: JsonPropertyName("max_value")] double? MaxValue,
    [property: JsonPropertyName("mean_value")] double? MeanValue,
    [property: JsonPropertyName("points")] IReadOnlyList<EntropyTopomapPointDto> Points,
    [property: JsonPropertyName("grid_width")] int GridWidth,
    [property: JsonPropertyName("grid_height")] int GridHeight,
    [property: JsonPropertyName("grid_values")] IReadOnlyList<IReadOnlyList<double?>> GridValues);

public sealed record EntropyAnalyzeResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("implementation_version")] string ImplementationVersion,
    [property: JsonPropertyName("antropy_version")] string AntropyVersion,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("sampling_rate_hz")] double SamplingRateHz,
    [property: JsonPropertyName("segment_window_s")] double SegmentWindowSeconds,
    [property: JsonPropertyName("segment_step_s")] double SegmentStepSeconds,
    [property: JsonPropertyName("min_valid_windows")] int MinValidWindows,
    [property: JsonPropertyName("total_window_count")] int TotalWindowCount,
    [property: JsonPropertyName("channel_names")] IReadOnlyList<string> ChannelNames,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("channels")] IReadOnlyList<EntropyChannelResultDto> Channels,
    [property: JsonPropertyName("permutation_topomap")] EntropyTopomapDto PermutationTopomap,
    [property: JsonPropertyName("spectral_topomap")] EntropyTopomapDto SpectralTopomap,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
