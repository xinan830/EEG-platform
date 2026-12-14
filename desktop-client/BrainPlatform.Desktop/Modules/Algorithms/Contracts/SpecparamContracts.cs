using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record SpecparamAnalyzeRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("window_s")] double WindowSeconds = 30.0,
    [property: JsonPropertyName("freq_min_hz")] double FreqMinHz = 2.0,
    [property: JsonPropertyName("freq_max_hz")] double FreqMaxHz = 40.0,
    [property: JsonPropertyName("aperiodic_mode")] string AperiodicMode = "fixed",
    [property: JsonPropertyName("max_n_peaks")] int MaxPeaks = 5,
    [property: JsonPropertyName("min_peak_height")] double MinPeakHeight = 0.20,
    [property: JsonPropertyName("peak_width_min_hz")] double PeakWidthMinHz = 1.0,
    [property: JsonPropertyName("peak_width_max_hz")] double PeakWidthMaxHz = 8.0,
    [property: JsonPropertyName("peak_threshold")] double PeakThreshold = 2.5,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record SpecparamPeakDto(
    [property: JsonPropertyName("band")] string Band,
    [property: JsonPropertyName("color_hex")] string ColorHex,
    [property: JsonPropertyName("center_freq_hz")] double CenterFreqHz,
    [property: JsonPropertyName("power_log10")] double PowerLog10,
    [property: JsonPropertyName("bandwidth_hz")] double BandwidthHz,
    [property: JsonPropertyName("sigma_hz")] double SigmaHz,
    [property: JsonPropertyName("curve_log10")] IReadOnlyList<double> CurveLog10,
    [property: JsonPropertyName("snr")] double? Snr = null,
    [property: JsonPropertyName("subwindow_stability")] double? SubwindowStability = null,
    [property: JsonPropertyName("quality_status")] string QualityStatus = "reliable",
    [property: JsonPropertyName("quality_flags")] IReadOnlyList<string>? QualityFlags = null);

public sealed record SpecparamChannelResultDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("success")] bool Success,
    [property: JsonPropertyName("reason")] string? Reason,
    [property: JsonPropertyName("offset")] double? Offset,
    [property: JsonPropertyName("exponent")] double? Exponent,
    [property: JsonPropertyName("knee")] double? Knee,
    [property: JsonPropertyName("r_squared")] double? RSquared,
    [property: JsonPropertyName("mae")] double? Mae,
    [property: JsonPropertyName("original_log10")] IReadOnlyList<double> OriginalLog10,
    [property: JsonPropertyName("modeled_log10")] IReadOnlyList<double> ModeledLog10,
    [property: JsonPropertyName("aperiodic_log10")] IReadOnlyList<double> AperiodicLog10,
    [property: JsonPropertyName("flattened_log10")] IReadOnlyList<double> FlattenedLog10,
    [property: JsonPropertyName("peaks")] IReadOnlyList<SpecparamPeakDto> Peaks,
    [property: JsonPropertyName("knee_freq_hz")] double? KneeFreqHz = null,
    [property: JsonPropertyName("quality_status")] string QualityStatus = "valid",
    [property: JsonPropertyName("quality_flags")] IReadOnlyList<string>? QualityFlags = null,
    [property: JsonPropertyName("signal_quality")] string SignalQuality = "valid",
    [property: JsonPropertyName("aperiodic_quality")] string AperiodicQuality = "valid",
    [property: JsonPropertyName("reliable_peak_count")] int ReliablePeakCount = 0);

public sealed record SpecparamTopomapPointDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("x")] double X,
    [property: JsonPropertyName("y")] double Y,
    [property: JsonPropertyName("exponent")] double Exponent);

public sealed record SpecparamTopomapDto(
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("min_exponent")] double MinExponent,
    [property: JsonPropertyName("max_exponent")] double MaxExponent,
    [property: JsonPropertyName("mean_exponent")] double MeanExponent,
    [property: JsonPropertyName("points")] IReadOnlyList<SpecparamTopomapPointDto> Points,
    [property: JsonPropertyName("grid_width")] int GridWidth,
    [property: JsonPropertyName("grid_height")] int GridHeight,
    [property: JsonPropertyName("grid_values")] IReadOnlyList<IReadOnlyList<double?>> GridValues,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason = null);

public sealed record SpecparamAnalyzeResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_window_s")] double RequestedWindowSeconds,
    [property: JsonPropertyName("actual_start_s")] double ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double ActualEndSeconds,
    [property: JsonPropertyName("sfreq_hz")] double SampleRateHz,
    [property: JsonPropertyName("freq_min_hz")] double FreqMinHz,
    [property: JsonPropertyName("freq_max_hz")] double FreqMaxHz,
    [property: JsonPropertyName("aperiodic_mode")] string AperiodicMode,
    [property: JsonPropertyName("clean_segment_count")] int CleanSegmentCount,
    [property: JsonPropertyName("total_segment_count")] int TotalSegmentCount,
    [property: JsonPropertyName("welch_window_s")] double WelchWindowSeconds,
    [property: JsonPropertyName("freqs_hz")] IReadOnlyList<double> FreqsHz,
    [property: JsonPropertyName("channel_names")] IReadOnlyList<string> ChannelNames,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("channels")] IReadOnlyList<SpecparamChannelResultDto> Channels,
    [property: JsonPropertyName("exponent_topomap")] SpecparamTopomapDto ExponentTopomap,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
