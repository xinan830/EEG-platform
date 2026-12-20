using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record MultiWindowSideItem(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("condition_label")] string ConditionLabel,
    [property: JsonPropertyName("window_key")] string WindowKey,
    [property: JsonPropertyName("pair_key")] string? PairKey,
    [property: JsonPropertyName("start_s")] double StartS,
    [property: JsonPropertyName("end_s")] double EndS,
    [property: JsonPropertyName("montage_id")] string? MontageId,
    [property: JsonPropertyName("selected_reference")] string SelectedReference,
    [property: JsonPropertyName("channel_names")] IReadOnlyList<string> ChannelNames,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0,
    [property: JsonPropertyName("band")] string Band = "alpha",
    [property: JsonPropertyName("connectivity_metric")] string ConnectivityMetric = "wpli",
    [property: JsonPropertyName("preprocessing"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("custom_low_hz")] double? CustomLowHz = null,
    [property: JsonPropertyName("custom_high_hz")] double? CustomHighHz = null,
    [property: JsonPropertyName("specparam_freq_min_hz")] double SpecparamFreqMinHz = 2,
    [property: JsonPropertyName("specparam_freq_max_hz")] double SpecparamFreqMaxHz = 40,
    [property: JsonPropertyName("specparam_mode")] string SpecparamMode = "fixed",
    [property: JsonPropertyName("specparam_max_peaks")] int SpecparamMaxPeaks = 5,
    [property: JsonPropertyName("expected_source_sha256")] string? ExpectedSourceSha256 = null,
    [property: JsonPropertyName("source_snapshot_digest")] string? SourceSnapshotDigest = null);

public sealed record MultiWindowComparisonComputeRequest(
    [property: JsonPropertyName("rule_version")] string RuleVersion,
    [property: JsonPropertyName("pairing_mode")] string PairingMode,
    [property: JsonPropertyName("allow_common_channel_subset")] bool AllowCommonChannelSubset,
    [property: JsonPropertyName("metrics")] IReadOnlyList<string> Metrics,
    [property: JsonPropertyName("condition_a_windows")] IReadOnlyList<MultiWindowSideItem> ConditionAWindows,
    [property: JsonPropertyName("condition_b_windows")] IReadOnlyList<MultiWindowSideItem> ConditionBWindows,
    [property: JsonPropertyName("preview_digest")] string? PreviewDigest = null);

public sealed record MultiWindowEntryDto(
    [property: JsonPropertyName("condition")] string Condition,
    [property: JsonPropertyName("window_key")] string WindowKey,
    [property: JsonPropertyName("pair_key")] string? PairKey,
    [property: JsonPropertyName("recording_key")] string RecordingKey,
    [property: JsonPropertyName("start_s")] double StartS,
    [property: JsonPropertyName("end_s")] double EndS,
    [property: JsonPropertyName("effective_duration_s")] double EffectiveDurationS,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("exclusion_reason")] string? ExclusionReason);

public sealed record MultiWindowMetricSummaryDto(
    [property: JsonPropertyName("metric")] string Metric,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("unit")] string Unit,
    [property: JsonPropertyName("delta_unit")] string DeltaUnit,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("n_valid_a")] int NValidA,
    [property: JsonPropertyName("n_excluded_a")] int NExcludedA,
    [property: JsonPropertyName("mean_a")] double? MeanA,
    [property: JsonPropertyName("median_a")] double? MedianA,
    [property: JsonPropertyName("sample_std_a")] double? SampleStdA,
    [property: JsonPropertyName("n_valid_b")] int NValidB,
    [property: JsonPropertyName("n_excluded_b")] int NExcludedB,
    [property: JsonPropertyName("mean_b")] double? MeanB,
    [property: JsonPropertyName("median_b")] double? MedianB,
    [property: JsonPropertyName("sample_std_b")] double? SampleStdB,
    [property: JsonPropertyName("delta_mean")] double? DeltaMean,
    [property: JsonPropertyName("delta_median")] double? DeltaMedian,
    [property: JsonPropertyName("delta_sample_std")] double? DeltaSampleStd,
    [property: JsonPropertyName("n_pairs")] int NPairs,
    [property: JsonPropertyName("reasons")] IReadOnlyList<string> Reasons);

public sealed record MultiWindowComparisonResponse(
    [property: JsonPropertyName("comparison_id")] string ComparisonId,
    [property: JsonPropertyName("rule_version")] string RuleVersion,
    [property: JsonPropertyName("preview_digest")] string PreviewDigest,
    [property: JsonPropertyName("same_recording")] bool SameRecording,
    [property: JsonPropertyName("cross_recording_gate_enabled")] bool CrossRecordingGateEnabled,
    [property: JsonPropertyName("pairing_mode")] string PairingMode,
    [property: JsonPropertyName("windows")] IReadOnlyList<MultiWindowEntryDto> Windows,
    [property: JsonPropertyName("summaries")] IReadOnlyList<MultiWindowMetricSummaryDto> Summaries,
    [property: JsonPropertyName("csv_content")] string CsvContent,
    [property: JsonPropertyName("sidecar_json")] string SidecarJson,
    [property: JsonPropertyName("export_sha256")] string ExportSha256);
