using System.Text.Json;
using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record ComparisonSideRequest(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("condition_label")] string ConditionLabel,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("montage_id")] string MontageId,
    [property: JsonPropertyName("selected_reference")] string SelectedReference,
    [property: JsonPropertyName("channel_names")] IReadOnlyList<string> ChannelNames,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0d,
    [property: JsonPropertyName("high_hz")] double HighHz = 40.0d,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0d,
    [property: JsonPropertyName("band")] string Band = "alpha",
    [property: JsonPropertyName("connectivity_metric")] string ConnectivityMetric = "wpli",
    [property: JsonPropertyName("specparam_freq_min_hz")] double SpecparamFreqMinHz = 2.0d,
    [property: JsonPropertyName("specparam_freq_max_hz")] double SpecparamFreqMaxHz = 40.0d,
    [property: JsonPropertyName("specparam_mode")] string SpecparamMode = "fixed",
    [property: JsonPropertyName("preprocessing"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("source_snapshot_digest")] string? SourceSnapshotDigest = null,
    [property: JsonPropertyName("expected_source_sha256")] string? ExpectedSourceSha256 = null,
    [property: JsonPropertyName("custom_low_hz")] double? CustomLowHz = null,
    [property: JsonPropertyName("custom_high_hz")] double? CustomHighHz = null,
    [property: JsonPropertyName("specparam_max_peaks")] int SpecparamMaxPeaks = 5);

public sealed record ComparisonPreviewRequest(
    [property: JsonPropertyName("side_a")] ComparisonSideRequest SideA,
    [property: JsonPropertyName("side_b")] ComparisonSideRequest SideB,
    [property: JsonPropertyName("metrics")] IReadOnlyList<string> Metrics,
    [property: JsonPropertyName("rule_version")] string RuleVersion = "eeg-comparison-v1",
    [property: JsonPropertyName("allow_common_channel_subset")] bool AllowCommonChannelSubset = false,
    [property: JsonPropertyName("confirm_missing_subject_same_person")] bool ConfirmMissingSubjectSamePerson = false);

public sealed record ComparisonComputeRequest(
    [property: JsonPropertyName("side_a")] ComparisonSideRequest SideA,
    [property: JsonPropertyName("side_b")] ComparisonSideRequest SideB,
    [property: JsonPropertyName("metrics")] IReadOnlyList<string> Metrics,
    [property: JsonPropertyName("rule_version")] string RuleVersion = "eeg-comparison-v1",
    [property: JsonPropertyName("allow_common_channel_subset")] bool AllowCommonChannelSubset = false,
    [property: JsonPropertyName("confirm_missing_subject_same_person")] bool ConfirmMissingSubjectSamePerson = false,
    [property: JsonPropertyName("preview_digest")] string? PreviewDigest = null);

public sealed record ComparisonSideSummaryDto(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("condition_label")] string ConditionLabel,
    [property: JsonPropertyName("source_sha256")] string SourceSha256,
    [property: JsonPropertyName("montage_id")] string MontageId,
    [property: JsonPropertyName("selected_reference")] string SelectedReference,
    [property: JsonPropertyName("effective_reference")] string EffectiveReference,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_end_s")] double RequestedEndSeconds,
    [property: JsonPropertyName("effective_start_s")] double EffectiveStartSeconds,
    [property: JsonPropertyName("effective_end_s")] double EffectiveEndSeconds,
    [property: JsonPropertyName("duration_s")] double DurationSeconds,
    [property: JsonPropertyName("sfreq_hz")] double SfreqHz,
    [property: JsonPropertyName("channel_count")] int ChannelCount,
    [property: JsonPropertyName("effective_channels")] IReadOnlyList<string> EffectiveChannels,
    [property: JsonPropertyName("preprocessing_identity")] string PreprocessingIdentity,
    [property: JsonPropertyName("project_key")] string? ProjectKey = null,
    [property: JsonPropertyName("subject_key")] string? SubjectKey = null);

public sealed record ComparisonMetricResultDto(
    [property: JsonPropertyName("metric")] string Metric,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("reasons")] IReadOnlyList<string> Reasons,
    [property: JsonPropertyName("unit")] string Unit,
    [property: JsonPropertyName("direction")] string Direction,
    [property: JsonPropertyName("summary")] JsonElement Summary,
    [property: JsonPropertyName("rows")] IReadOnlyList<JsonElement> Rows,
    [property: JsonPropertyName("payload")] JsonElement? Payload = null);

public sealed record ComparisonPreviewResponse(
    [property: JsonPropertyName("comparison_id")] string ComparisonId,
    [property: JsonPropertyName("request_id")] string? RequestId,
    [property: JsonPropertyName("rule_version")] string RuleVersion,
    [property: JsonPropertyName("preview_digest")] string PreviewDigest,
    [property: JsonPropertyName("same_recording")] bool SameRecording,
    [property: JsonPropertyName("subject_verification")] string SubjectVerification,
    [property: JsonPropertyName("overlap_notice")] string? OverlapNotice,
    [property: JsonPropertyName("side_a_summary")] ComparisonSideSummaryDto SideASummary,
    [property: JsonPropertyName("side_b_summary")] ComparisonSideSummaryDto SideBSummary,
    [property: JsonPropertyName("metrics")] IReadOnlyList<ComparisonMetricResultDto> Metrics);

public sealed record ComparisonComputeResponse(
    [property: JsonPropertyName("comparison_id")] string ComparisonId,
    [property: JsonPropertyName("request_id")] string? RequestId,
    [property: JsonPropertyName("rule_version")] string RuleVersion,
    [property: JsonPropertyName("preview_digest")] string PreviewDigest,
    [property: JsonPropertyName("same_recording")] bool SameRecording,
    [property: JsonPropertyName("subject_verification")] string SubjectVerification,
    [property: JsonPropertyName("overlap_notice")] string? OverlapNotice,
    [property: JsonPropertyName("side_a_summary")] ComparisonSideSummaryDto SideASummary,
    [property: JsonPropertyName("side_b_summary")] ComparisonSideSummaryDto SideBSummary,
    [property: JsonPropertyName("metrics")] IReadOnlyList<ComparisonMetricResultDto> Metrics,
    [property: JsonPropertyName("csv_content")] string CsvContent,
    [property: JsonPropertyName("sidecar_json")] string SidecarJson,
    [property: JsonPropertyName("export_sha256")] string ExportSha256);
