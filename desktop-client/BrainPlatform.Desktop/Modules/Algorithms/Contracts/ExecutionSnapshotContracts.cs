using System.Text.Json;
using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

/// <summary>Strongly typed mirror of backend execution-snapshot-v1.</summary>
public sealed record AnalysisExecutionSnapshotDto(
    [property: JsonPropertyName("schema_version")] string SchemaVersion,
    [property: JsonPropertyName("overall_status")] string OverallStatus,
    [property: JsonPropertyName("algorithm_id")] string AlgorithmId,
    [property: JsonPropertyName("algorithm_label")] string AlgorithmLabel,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("pipeline_kind")] string PipelineKind,
    [property: JsonPropertyName("dependency_scope")] SnapshotDependencyScopeDto DependencyScope,
    [property: JsonPropertyName("data_input")] SnapshotDataInputDto DataInput,
    [property: JsonPropertyName("time_window")] SnapshotTimeWindowDto TimeWindow,
    [property: JsonPropertyName("signal_processing")] SnapshotSignalProcessingDto SignalProcessing,
    [property: JsonPropertyName("algorithm_params")] IReadOnlyList<SnapshotParamItemDto> AlgorithmParams,
    [property: JsonPropertyName("quality_checks")] IReadOnlyList<SnapshotCheckItemDto> QualityChecks,
    [property: JsonPropertyName("reproducibility")] SnapshotReproducibilityDto Reproducibility);

public sealed record SnapshotDependencyScopeDto(
    [property: JsonPropertyName("depends_on_montage")] bool DependsOnMontage = true,
    [property: JsonPropertyName("depends_on_preprocessing")] bool DependsOnPreprocessing = true,
    [property: JsonPropertyName("depends_on_bad_channels")] bool DependsOnBadChannels = true,
    [property: JsonPropertyName("depends_on_artifact_rejection")] bool DependsOnArtifactRejection = true,
    [property: JsonPropertyName("depends_on_artifact_removal")] bool DependsOnArtifactRemoval = true,
    [property: JsonPropertyName("depends_on_filter")] bool DependsOnFilter = true,
    [property: JsonPropertyName("isolation_notice")] string? IsolationNotice = null);

public sealed record SnapshotDataInputDto(
    [property: JsonPropertyName("original_channel_count")] int? OriginalChannelCount,
    [property: JsonPropertyName("effective_channel_count")] int EffectiveChannelCount,
    [property: JsonPropertyName("effective_channels")] IReadOnlyList<string> EffectiveChannels,
    [property: JsonPropertyName("excluded_channels")] IReadOnlyList<string> ExcludedChannels,
    [property: JsonPropertyName("selected_montage_id")] string? SelectedMontageId,
    [property: JsonPropertyName("selected_reference")] string SelectedReference,
    [property: JsonPropertyName("effective_reference")] string EffectiveReference,
    [property: JsonPropertyName("original_sfreq_hz")] double? OriginalSfreqHz,
    [property: JsonPropertyName("effective_sfreq_hz")] double? EffectiveSfreqHz,
    [property: JsonPropertyName("input_unit")] string InputUnit,
    [property: JsonPropertyName("input_status")] string InputStatus);

public sealed record SnapshotTimeWindowDto(
    [property: JsonPropertyName("requested_start_s")] double? RequestedStartSeconds,
    [property: JsonPropertyName("requested_end_s")] double? RequestedEndSeconds,
    [property: JsonPropertyName("effective_start_s")] double? EffectiveStartSeconds,
    [property: JsonPropertyName("effective_end_s")] double? EffectiveEndSeconds,
    [property: JsonPropertyName("duration_s")] double? DurationSeconds,
    [property: JsonPropertyName("effective_clean_duration_s")] double? EffectiveCleanDurationSeconds,
    [property: JsonPropertyName("rejected_artifact_duration_s")] double? RejectedArtifactDurationSeconds,
    [property: JsonPropertyName("valid_coverage_ratio")] double? ValidCoverageRatio,
    [property: JsonPropertyName("effective_sample_count")] long? EffectiveSampleCount,
    [property: JsonPropertyName("scope_kind")] string ScopeKind);

public sealed record SnapshotSignalProcessingDto(
    [property: JsonPropertyName("preprocessing_enabled")] bool PreprocessingEnabled,
    [property: JsonPropertyName("pipeline_mode")] string PipelineMode,
    [property: JsonPropertyName("applied_steps")] IReadOnlyList<string> AppliedSteps,
    [property: JsonPropertyName("filter_low_hz")] double? FilterLowHz,
    [property: JsonPropertyName("filter_high_hz")] double? FilterHighHz,
    [property: JsonPropertyName("notch_hz")] double? NotchHz,
    [property: JsonPropertyName("filter_phase")] string? FilterPhase,
    [property: JsonPropertyName("bad_channel_policy")] string BadChannelPolicy,
    [property: JsonPropertyName("bad_channels")] IReadOnlyList<string> BadChannels,
    [property: JsonPropertyName("artifact_rejection_policy")] string ArtifactRejectionPolicy,
    [property: JsonPropertyName("artifact_rejected_duration_s")] double? ArtifactRejectedDurationSeconds,
    [property: JsonPropertyName("artifact_segment_count")] int? ArtifactSegmentCount,
    [property: JsonPropertyName("artifact_removal_method")] string ArtifactRemovalMethod,
    [property: JsonPropertyName("artifact_removal_applied")] bool ArtifactRemovalApplied,
    [property: JsonPropertyName("artifact_removal_reason")] string? ArtifactRemovalReason,
    [property: JsonPropertyName("ica_excluded_components")] IReadOnlyList<int> IcaExcludedComponents,
    [property: JsonPropertyName("ica_confirmed")] bool? IcaConfirmed,
    [property: JsonPropertyName("ica_fit_fingerprint")] string? IcaFitFingerprint,
    [property: JsonPropertyName("preprocessing_identity")] string PreprocessingIdentity);

public sealed record SnapshotParamItemDto(
    [property: JsonPropertyName("key")] string Key,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("value")] string Value);

public sealed record SnapshotCheckItemDto(
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("level")] string Level,
    [property: JsonPropertyName("message")] string Message);

public sealed record SnapshotReproducibilityDto(
    [property: JsonPropertyName("recording_key")] string RecordingKey,
    [property: JsonPropertyName("source_sha256")] string? SourceSha256,
    [property: JsonPropertyName("input_digest")] string? InputDigest,
    [property: JsonPropertyName("generated_at")] string GeneratedAt);

public static class ExecutionSnapshotParser
{
    private static readonly JsonSerializerOptions ReadOptions = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    private static readonly JsonSerializerOptions PrettyOptions = new()
    {
        WriteIndented = true,
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    public static AnalysisExecutionSnapshotDto? TryDeserialize(JsonElement? element)
    {
        if (element is not { ValueKind: JsonValueKind.Object } obj)
            return null;
        try
        {
            return obj.Deserialize<AnalysisExecutionSnapshotDto>(ReadOptions);
        }
        catch (JsonException)
        {
            return null;
        }
    }

    public static AnalysisExecutionSnapshotDto? TryExtractFromProvenance(JsonElement? provenance)
    {
        if (provenance is not { ValueKind: JsonValueKind.Object } obj)
            return null;
        return obj.TryGetProperty("execution_snapshot", out var snap)
            ? TryDeserialize(snap)
            : null;
    }

    public static AnalysisExecutionSnapshotDto? TryExtractFromProvenance(IReadOnlyDictionary<string, JsonElement>? provenance)
    {
        if (provenance is null)
            return null;
        return provenance.TryGetValue("execution_snapshot", out var snap)
            ? TryDeserialize(snap)
            : null;
    }

    public static AnalysisExecutionSnapshotDto? TryExtractFromProvenance(IReadOnlyDictionary<string, object?>? provenance)
    {
        if (provenance is null || !provenance.TryGetValue("execution_snapshot", out var raw) || raw is null)
            return null;
        if (raw is JsonElement el)
            return TryDeserialize(el);
        try
        {
            return JsonSerializer.Deserialize<AnalysisExecutionSnapshotDto>(JsonSerializer.Serialize(raw), ReadOptions);
        }
        catch (JsonException)
        {
            return null;
        }
    }

    public static string SerializePrettyJson(AnalysisExecutionSnapshotDto snapshot) =>
        JsonSerializer.Serialize(snapshot, PrettyOptions);
}
