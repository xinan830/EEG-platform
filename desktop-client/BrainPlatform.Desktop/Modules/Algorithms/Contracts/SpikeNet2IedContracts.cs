using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record SpikeNet2EligibilityIssueDto(
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels);

public sealed record SpikeNet2ModelAvailabilityDto(
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("code")] string Code,
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("contract_version")] string ContractVersion,
    [property: JsonPropertyName("model_id")] string? ModelId,
    [property: JsonPropertyName("model_version")] string? ModelVersion,
    [property: JsonPropertyName("onnx_sha256")] string? OnnxSha256,
    [property: JsonPropertyName("source_ckpt_sha256")] string? SourceCkptSha256,
    [property: JsonPropertyName("manifest_sha256")] string? ManifestSha256,
    [property: JsonPropertyName("onnxruntime_version")] string? OnnxRuntimeVersion,
    [property: JsonPropertyName("local_research_approved")] bool LocalResearchApproved,
    [property: JsonPropertyName("redistribution_allowed")] bool RedistributionAllowed,
    [property: JsonPropertyName("self_test_passed")] bool SelfTestPassed);

public sealed record SpikeNet2EligibilityResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("is_eligible")] bool IsEligible,
    [property: JsonPropertyName("contract_version")] string ContractVersion,
    [property: JsonPropertyName("fixed_sfreq_hz")] int FixedSfreqHz,
    [property: JsonPropertyName("fixed_window_samples")] int FixedWindowSamples,
    [property: JsonPropertyName("default_step_samples")] int DefaultStepSamples,
    [property: JsonPropertyName("source_sfreq_hz")] double SourceSfreqHz,
    [property: JsonPropertyName("duration_s")] double DurationSeconds,
    [property: JsonPropertyName("canonical_channels")] IReadOnlyList<string> CanonicalChannels,
    [property: JsonPropertyName("mapped_source_channels")] IReadOnlyList<string> MappedSourceChannels,
    [property: JsonPropertyName("alias_map")] IReadOnlyDictionary<string, string> AliasMap,
    [property: JsonPropertyName("excluded_channels")] IReadOnlyList<string> ExcludedChannels,
    [property: JsonPropertyName("issues")] IReadOnlyList<SpikeNet2EligibilityIssueDto> Issues,
    [property: JsonPropertyName("model")] SpikeNet2ModelAvailabilityDto Model);

public sealed record SpikeNet2CreateRunRequest(
    [property: JsonPropertyName("start_s")] double? StartSeconds = null,
    [property: JsonPropertyName("end_s")] double? EndSeconds = null,
    [property: JsonPropertyName("shared_reference_confirmed"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    bool SharedReferenceConfirmed = false,
    [property: JsonPropertyName("bandpass_notch"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    bool BandpassNotch = false,
    [property: JsonPropertyName("split_peaks")] bool SplitPeaks = false,
    [property: JsonPropertyName("assume_shared_reference"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    bool AssumeSharedReference = false);

public sealed record SpikeNet2RunResponse(
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("progress")] double Progress,
    [property: JsonPropertyName("requested_start_s")] double? RequestedStartSeconds,
    [property: JsonPropertyName("requested_end_s")] double? RequestedEndSeconds,
    [property: JsonPropertyName("actual_start_s")] double? ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double? ActualEndSeconds,
    [property: JsonPropertyName("actual_start_sample")] long? ActualStartSample,
    [property: JsonPropertyName("actual_end_sample")] long? ActualEndSample,
    [property: JsonPropertyName("valid_window_count")] int ValidWindowCount,
    [property: JsonPropertyName("invalid_window_count")] int InvalidWindowCount,
    [property: JsonPropertyName("valid_coverage_s")] double ValidCoverageSeconds,
    [property: JsonPropertyName("excluded_reasons")] IReadOnlyDictionary<string, int> ExcludedReasons,
    [property: JsonPropertyName("inference_key")] string? InferenceKey,
    [property: JsonPropertyName("contract_version")] string ContractVersion,
    [property: JsonPropertyName("model_version")] string? ModelVersion,
    [property: JsonPropertyName("onnx_sha256")] string? OnnxSha256,
    [property: JsonPropertyName("quality_mask_version")] string QualityMaskVersion,
    [property: JsonPropertyName("error_code")] string? ErrorCode,
    [property: JsonPropertyName("error_message")] string? ErrorMessage,
    [property: JsonPropertyName("created_at")] string CreatedAt,
    [property: JsonPropertyName("updated_at")] string UpdatedAt,
    [property: JsonPropertyName("execution_snapshot")] AnalysisExecutionSnapshotDto? ExecutionSnapshot = null);

public sealed record SpikeNet2SuppressedChannelDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("reason")] string Reason);

public sealed record SpikeNet2WindowScoreDto(
    [property: JsonPropertyName("window_index")] int WindowIndex,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("raw_start_sample")] long RawStartSample,
    [property: JsonPropertyName("raw_end_sample")] long RawEndSample,
    [property: JsonPropertyName("score")] double? Score,
    [property: JsonPropertyName("is_valid")] bool IsValid,
    [property: JsonPropertyName("invalid_reason")] string? InvalidReason,
    [property: JsonPropertyName("suppressed_channel_count")] int SuppressedChannelCount,
    [property: JsonPropertyName("suppressed_channels")] IReadOnlyList<SpikeNet2SuppressedChannelDto>? SuppressedChannels = null);

public sealed record SpikeNet2CreateCandidateVersionRequest(
    [property: JsonPropertyName("generation_threshold")] double GenerationThreshold,
    [property: JsonPropertyName("merge_gap_s")] double MergeGapSeconds,
    [property: JsonPropertyName("max_suppressed_channels")] int MaxSuppressedChannels = 36,
    [property: JsonPropertyName("split_peaks"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    bool SplitPeaks = false);

public sealed record SpikeNet2CandidateVersionDto(
    [property: JsonPropertyName("version_id")] string VersionId,
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("rules_version")] string RulesVersion,
    [property: JsonPropertyName("generation_threshold")] double GenerationThreshold,
    [property: JsonPropertyName("merge_gap_s")] double MergeGapSeconds,
    [property: JsonPropertyName("max_suppressed_channels")] int MaxSuppressedChannels,
    [property: JsonPropertyName("candidate_count")] int CandidateCount,
    [property: JsonPropertyName("confirmed_count")] int ConfirmedCount,
    [property: JsonPropertyName("excluded_count")] int ExcludedCount,
    [property: JsonPropertyName("valid_coverage_min")] double? ValidCoverageMinutes,
    [property: JsonPropertyName("candidate_density_per_min")] double? CandidateDensityPerMinute,
    [property: JsonPropertyName("confirmed_density_per_min")] double? ConfirmedDensityPerMinute,
    [property: JsonPropertyName("created_at")] string CreatedAt);

public sealed record SpikeNet2CandidateEventDto(
    [property: JsonPropertyName("event_id")] string EventId,
    [property: JsonPropertyName("version_id")] string VersionId,
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("span_start_s")] double SpanStartSeconds,
    [property: JsonPropertyName("span_end_s")] double SpanEndSeconds,
    [property: JsonPropertyName("representative_time_s")] double RepresentativeTimeSeconds,
    [property: JsonPropertyName("representative_window_index")] int RepresentativeWindowIndex,
    [property: JsonPropertyName("peak_score")] double PeakScore,
    [property: JsonPropertyName("window_count")] int WindowCount,
    [property: JsonPropertyName("review_status")] string ReviewStatus,
    [property: JsonPropertyName("review_revision")] int ReviewRevision,
    [property: JsonPropertyName("note")] string? Note);

public sealed record SpikeNet2CandidatePageResponse(
    [property: JsonPropertyName("version")] SpikeNet2CandidateVersionDto Version,
    [property: JsonPropertyName("display_min_score")] double? DisplayMinScore,
    [property: JsonPropertyName("total_candidates")] int TotalCandidates,
    [property: JsonPropertyName("filtered_count")] int FilteredCount,
    [property: JsonPropertyName("page")] int Page,
    [property: JsonPropertyName("page_size")] int PageSize,
    [property: JsonPropertyName("items")] IReadOnlyList<SpikeNet2CandidateEventDto> Items);

public sealed record SpikeNet2ReviewPatchRequest(
    [property: JsonPropertyName("expected_revision")] int ExpectedRevision,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("note")] string? Note = null);

public sealed record SpikeNet2ReviewRevisionDto(
    [property: JsonPropertyName("event_id")] string EventId,
    [property: JsonPropertyName("revision")] int Revision,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("note")] string? Note,
    [property: JsonPropertyName("updated_at")] string UpdatedAt);

public sealed record SpikeNet2ExportMetadataDto(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("candidate_version_id")] string CandidateVersionId,
    [property: JsonPropertyName("contract_version")] string ContractVersion,
    [property: JsonPropertyName("model_version")] string ModelVersion,
    [property: JsonPropertyName("onnx_sha256")] string OnnxSha256,
    [property: JsonPropertyName("inference_key")] string InferenceKey,
    [property: JsonPropertyName("quality_mask_version")] string QualityMaskVersion,
    [property: JsonPropertyName("generation_threshold")] double GenerationThreshold,
    [property: JsonPropertyName("merge_gap_s")] double MergeGapSeconds,
    [property: JsonPropertyName("display_min_score")] double? DisplayMinScore,
    [property: JsonPropertyName("time_unit")] string TimeUnit,
    [property: JsonPropertyName("valid_coverage_s")] double ValidCoverageSeconds,
    [property: JsonPropertyName("valid_coverage_min")] double? ValidCoverageMinutes,
    [property: JsonPropertyName("excluded_reasons")] IReadOnlyDictionary<string, int> ExcludedReasons,
    [property: JsonPropertyName("include_free_notes")] bool IncludeFreeNotes,
    [property: JsonPropertyName("include_paths_or_identity")] bool IncludePathsOrIdentity,
    [property: JsonPropertyName("rules_version")] string? RulesVersion = null,
    [property: JsonPropertyName("max_suppressed_channels")] int MaxSuppressedChannels = 36);

public sealed record SpikeNet2ExportResponse(
    [property: JsonPropertyName("metadata")] SpikeNet2ExportMetadataDto Metadata,
    [property: JsonPropertyName("total_candidates")] int TotalCandidates,
    [property: JsonPropertyName("filtered_count")] int FilteredCount,
    [property: JsonPropertyName("confirmed_count")] int ConfirmedCount,
    [property: JsonPropertyName("excluded_count")] int ExcludedCount,
    [property: JsonPropertyName("items")] IReadOnlyList<SpikeNet2CandidateEventDto> Items);

public sealed record SpikeNet2MarkerWriteResultDto(
    [property: JsonPropertyName("deduplicated")] bool Deduplicated,
    [property: JsonPropertyName("marker_id")] string MarkerId,
    [property: JsonPropertyName("time_s")] double TimeSeconds,
    [property: JsonPropertyName("label")] string Label);

public sealed record IedSleepEpoch(
    [property: JsonPropertyName("start_s")] double Start,
    [property: JsonPropertyName("end_s")] double End,
    [property: JsonPropertyName("stage")] string Stage);

public sealed record IedSleepRequest(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("staging_digest")] string Digest,
    [property: JsonPropertyName("epochs")] IedSleepEpoch[] Epochs);

public sealed record IedStageSummary(
    [property: JsonPropertyName("stage")] string Stage,
    [property: JsonPropertyName("coverage_s")] double Coverage,
    [property: JsonPropertyName("candidates")] int Candidates,
    [property: JsonPropertyName("confirmed")] int Confirmed,
    [property: JsonPropertyName("candidates_per_min")] double? CandidateRate,
    [property: JsonPropertyName("confirmed_per_min")] double? ConfirmedRate);
