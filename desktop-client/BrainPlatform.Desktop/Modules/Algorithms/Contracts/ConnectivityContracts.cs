using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record ConnectivityWindowRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("window_s")] double WindowSeconds,
    [property: JsonPropertyName("metric")] string Metric = "wpli",
    [property: JsonPropertyName("band")] string Band = "alpha",
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record ConnectivityEdgeDto(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("target")] string Target,
    [property: JsonPropertyName("weight")] double Weight);

public sealed record ConnectivityHubDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("weighted_degree")] double WeightedDegree,
    [property: JsonPropertyName("mean_strength")] double MeanStrength,
    [property: JsonPropertyName("strongest_partner")] string? StrongestPartner,
    [property: JsonPropertyName("strongest_weight")] double? StrongestWeight);

public sealed record ConnectivityWindowResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("metric")] string Metric,
    [property: JsonPropertyName("metric_label")] string MetricLabel,
    [property: JsonPropertyName("band")] string Band,
    [property: JsonPropertyName("band_label")] string BandLabel,
    [property: JsonPropertyName("band_range_hz")] IReadOnlyList<double> BandRangeHz,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_window_s")] double RequestedWindowSeconds,
    [property: JsonPropertyName("actual_start_s")] double ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double ActualEndSeconds,
    [property: JsonPropertyName("sfreq_hz")] double SamplingRateHz,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("matrix")] IReadOnlyList<IReadOnlyList<double>> Matrix,
    [property: JsonPropertyName("edges")] IReadOnlyList<ConnectivityEdgeDto> Edges,
    [property: JsonPropertyName("hubs")] IReadOnlyList<ConnectivityHubDto> Hubs,
    [property: JsonPropertyName("mean_strength")] double MeanStrength,
    [property: JsonPropertyName("max_strength")] double MaxStrength,
    [property: JsonPropertyName("epoch_count")] int EpochCount,
    [property: JsonPropertyName("clean_epoch_count")] int CleanEpochCount,
    [property: JsonPropertyName("epoch_s")] double EpochSeconds,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("excluded_unusable_channels")] IReadOnlyList<string>? ExcludedUnusableChannels = null,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
