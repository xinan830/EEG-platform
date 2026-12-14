using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record MicrostatesAnalyzeRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("window_s")] double WindowSeconds = 60.0,
    [property: JsonPropertyName("n_clusters")] int ClusterCount = 4,
    [property: JsonPropertyName("bandpass")] string Bandpass = "2-20",
    [property: JsonPropertyName("min_segment_ms")] double MinSegmentMs = 20.0,
    [property: JsonPropertyName("smooth_window_ms")] double SmoothWindowMs = 20.0,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record MicrostateTopomapPoint(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("x")] double X,
    [property: JsonPropertyName("y")] double Y,
    [property: JsonPropertyName("value_uv")] double ValueUv);

public sealed record MicrostateClassSummary(
    [property: JsonPropertyName("index")] int Index,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("title")] string Title,
    [property: JsonPropertyName("color_hex")] string ColorHex,
    [property: JsonPropertyName("gev")] double Gev,
    [property: JsonPropertyName("mean_duration_ms")] double MeanDurationMs,
    [property: JsonPropertyName("occurrence_hz")] double OccurrenceHz,
    [property: JsonPropertyName("coverage_ratio")] double CoverageRatio,
    [property: JsonPropertyName("channel_values_uv")] IReadOnlyList<double> ChannelValuesUv,
    [property: JsonPropertyName("points")] IReadOnlyList<MicrostateTopomapPoint> Points,
    [property: JsonPropertyName("grid_width")] int GridWidth,
    [property: JsonPropertyName("grid_height")] int GridHeight,
    [property: JsonPropertyName("grid_values")] IReadOnlyList<IReadOnlyList<double?>> GridValues);

public sealed record MicrostateSegmentRun(
    [property: JsonPropertyName("state")] int State,
    [property: JsonPropertyName("start_ms")] double StartMs,
    [property: JsonPropertyName("end_ms")] double EndMs);

public sealed record MicrostatesAnalyzeResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_window_s")] double RequestedWindowSeconds,
    [property: JsonPropertyName("actual_start_s")] double ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double ActualEndSeconds,
    [property: JsonPropertyName("duration_ms")] double DurationMs,
    [property: JsonPropertyName("clean_duration_s")] double CleanDurationSeconds,
    [property: JsonPropertyName("sfreq_raw_hz")] double RawSampleRateHz,
    [property: JsonPropertyName("sfreq_effective_hz")] double EffectiveSampleRateHz,
    [property: JsonPropertyName("n_clusters")] int ClusterCount,
    [property: JsonPropertyName("bandpass")] string Bandpass,
    [property: JsonPropertyName("min_segment_ms")] double MinSegmentMs,
    [property: JsonPropertyName("smooth_window_ms")] double SmoothWindowMs,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("gfp_peak_count")] int GfpPeakCount,
    [property: JsonPropertyName("used_gfp_peak_count")] int UsedGfpPeakCount,
    [property: JsonPropertyName("max_abs_uv")] double MaxAbsUv,
    [property: JsonPropertyName("classes")] IReadOnlyList<MicrostateClassSummary> Classes,
    [property: JsonPropertyName("segments")] IReadOnlyList<MicrostateSegmentRun> Segments,
    [property: JsonPropertyName("gfp_uv")] IReadOnlyList<double> GfpUv,
    [property: JsonPropertyName("gfp_step_ms")] double GfpStepMs,
    [property: JsonPropertyName("transition_matrix")] IReadOnlyList<IReadOnlyList<double>> TransitionMatrix,
    [property: JsonPropertyName("expected_transition_matrix")] IReadOnlyList<IReadOnlyList<double>> ExpectedTransitionMatrix,
    [property: JsonPropertyName("transition_matrix_with_self")] IReadOnlyList<IReadOnlyList<double>> TransitionMatrixWithSelf,
    [property: JsonPropertyName("global_gev")] double GlobalGev,
    [property: JsonPropertyName("global_mean_duration_ms")] double GlobalMeanDurationMs,
    [property: JsonPropertyName("transition_frequency_hz")] double TransitionFrequencyHz,
    [property: JsonPropertyName("shannon_entropy_bits")] double ShannonEntropyBits,
    [property: JsonPropertyName("dominant_sequence")] string DominantSequence,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
