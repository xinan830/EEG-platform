using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record SignalQualityMetricDictionaryItemDto(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("name_zh")] string NameZh,
    [property: JsonPropertyName("definition")] string Definition,
    [property: JsonPropertyName("unit")] string Unit,
    [property: JsonPropertyName("window_s")] double WindowS,
    [property: JsonPropertyName("step_s")] double StepS,
    [property: JsonPropertyName("min_samples")] int MinSamples,
    [property: JsonPropertyName("min_sfreq_hz")] double MinSfreqHz,
    [property: JsonPropertyName("threshold_source")] string ThresholdSource,
    [property: JsonPropertyName("advisory_only")] bool AdvisoryOnly,
    [property: JsonPropertyName("unavailable_reasons")] IReadOnlyList<string> UnavailableReasons);

public sealed record SignalQualityDictionaryResponse(
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("threshold_version")] string ThresholdVersion,
    [property: JsonPropertyName("metrics")] IReadOnlyList<SignalQualityMetricDictionaryItemDto> Metrics);

public sealed record SignalQualityAssessRequest(
    [property: JsonPropertyName("start_s")] double StartS,
    [property: JsonPropertyName("end_s")] double? EndS,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0,
    [property: JsonPropertyName("window_s")] double WindowS = 4.0,
    [property: JsonPropertyName("step_s")] double StepS = 2.0,
    [property: JsonPropertyName("preprocessing"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] OfflinePreprocessingConfigPayload? Preprocessing = null);

public sealed record SignalQualityWindowCellDto(
    [property: JsonPropertyName("window_index")] int WindowIndex,
    [property: JsonPropertyName("start_sample")] long StartSample,
    [property: JsonPropertyName("end_sample")] long EndSample,
    [property: JsonPropertyName("start_s")] double StartS,
    [property: JsonPropertyName("end_s")] double EndS,
    [property: JsonPropertyName("coverage_ratio")] double CoverageRatio,
    [property: JsonPropertyName("missing_ratio")] double MissingRatio,
    [property: JsonPropertyName("flatline")] bool Flatline,
    [property: JsonPropertyName("raw_ptp_uv")] double? RawPtpUv,
    [property: JsonPropertyName("processed_ptp_uv")] double? ProcessedPtpUv,
    [property: JsonPropertyName("raw_line_noise_db")] double? RawLineNoiseDb,
    [property: JsonPropertyName("raw_line_noise_reason")] string? RawLineNoiseReason,
    [property: JsonPropertyName("flags")] IReadOnlyList<string> Flags);

public sealed record SignalQualityChannelSummaryDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("role")] string Role,
    [property: JsonPropertyName("is_excluded_after_preprocessing")] bool IsExcludedAfterPreprocessing,
    [property: JsonPropertyName("is_interpolated")] bool IsInterpolated,
    [property: JsonPropertyName("raw_available_samples")] long RawAvailableSamples,
    [property: JsonPropertyName("missing_samples")] long MissingSamples,
    [property: JsonPropertyName("rejected_samples")] long RejectedSamples,
    [property: JsonPropertyName("interpolated_samples")] long InterpolatedSamples,
    [property: JsonPropertyName("effective_samples")] long EffectiveSamples,
    [property: JsonPropertyName("common_valid_samples")] long CommonValidSamples,
    [property: JsonPropertyName("raw_available_duration_s")] double RawAvailableDurationS,
    [property: JsonPropertyName("rejected_duration_s")] double RejectedDurationS,
    [property: JsonPropertyName("interpolated_duration_s")] double InterpolatedDurationS,
    [property: JsonPropertyName("effective_duration_s")] double EffectiveDurationS,
    [property: JsonPropertyName("effective_coverage_ratio")] double EffectiveCoverageRatio,
    [property: JsonPropertyName("raw_coverage_ratio")] double RawCoverageRatio,
    [property: JsonPropertyName("missing_ratio")] double MissingRatio,
    [property: JsonPropertyName("flatline_ratio")] double? FlatlineRatio,
    [property: JsonPropertyName("raw_max_ptp_uv")] double? RawMaxPtpUv,
    [property: JsonPropertyName("processed_max_ptp_uv")] double? ProcessedMaxPtpUv,
    [property: JsonPropertyName("raw_line_noise_db")] double? RawLineNoiseDb,
    [property: JsonPropertyName("raw_line_noise_reason")] string? RawLineNoiseReason,
    [property: JsonPropertyName("processed_line_noise_db")] double? ProcessedLineNoiseDb,
    [property: JsonPropertyName("processed_line_noise_reason")] string? ProcessedLineNoiseReason,
    [property: JsonPropertyName("line_noise_delta_db")] double? LineNoiseDeltaDb,
    [property: JsonPropertyName("windows")] IReadOnlyList<SignalQualityWindowCellDto> Windows,
    [property: JsonPropertyName("suspected_emg")] QualityHint? Emg = null,
    [property: JsonPropertyName("suspected_eog")] QualityHint? Eog = null,
    [property: JsonPropertyName("suspected_bridging")] QualityHint? Bridging = null);

public sealed record QualityHint(
    [property: JsonPropertyName("flagged")] bool Flagged,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("note")] string? Note = null);

public sealed record SignalQualityAssessResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("recording_key")] string RecordingKey,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("threshold_version")] string ThresholdVersion,
    [property: JsonPropertyName("sfreq_hz")] double SfreqHz,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartS,
    [property: JsonPropertyName("requested_end_s")] double RequestedEndS,
    [property: JsonPropertyName("effective_start_s")] double EffectiveStartS,
    [property: JsonPropertyName("effective_end_s")] double EffectiveEndS,
    [property: JsonPropertyName("start_sample")] long StartSample,
    [property: JsonPropertyName("end_sample")] long EndSample,
    [property: JsonPropertyName("window_s")] double WindowS,
    [property: JsonPropertyName("step_s")] double StepS,
    [property: JsonPropertyName("channel_names")] IReadOnlyList<string> ChannelNames,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("channels")] IReadOnlyList<SignalQualityChannelSummaryDto> Channels,
    [property: JsonPropertyName("interpretation_notice")] string InterpretationNotice,
    [property: JsonPropertyName("csv_content")] string CsvContent,
    [property: JsonPropertyName("evidence_json")] string EvidenceJson,
    [property: JsonPropertyName("export_sha256")] string ExportSha256);
