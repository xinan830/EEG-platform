using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record SleepStagingChannelCandidateDto(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("primary_type")] string PrimaryType,
    [property: JsonPropertyName("site")] string? Site,
    [property: JsonPropertyName("is_eog_proxy")] bool IsEogProxy,
    [property: JsonPropertyName("source_key")] string SourceKey,
    [property: JsonPropertyName("identity_source")] string? IdentitySource);

public sealed record SleepStagingOptionsResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("montage_id")] string? MontageId,
    [property: JsonPropertyName("duration_s")] double DurationSeconds,
    [property: JsonPropertyName("sampling_rate_hz")] double SamplingRateHz,
    [property: JsonPropertyName("epoch_count")] int EpochCount,
    [property: JsonPropertyName("epoch_duration_s")] double EpochDurationSeconds,
    [property: JsonPropertyName("trailing_unscored_s")] double TrailingUnscoredSeconds,
    [property: JsonPropertyName("is_eligible")] bool IsEligible,
    [property: JsonPropertyName("blocking_code")] string? BlockingCode,
    [property: JsonPropertyName("blocking_message")] string? BlockingMessage,
    [property: JsonPropertyName("eeg_channels")] IReadOnlyList<SleepStagingChannelCandidateDto> EegChannels,
    [property: JsonPropertyName("eog_channels")] IReadOnlyList<SleepStagingChannelCandidateDto> EogChannels,
    [property: JsonPropertyName("emg_channels")] IReadOnlyList<SleepStagingChannelCandidateDto> EmgChannels,
    [property: JsonPropertyName("recommended_eeg_channel")] string? RecommendedEegChannel,
    [property: JsonPropertyName("recommended_eog_source_key")] string? RecommendedEogSourceKey,
    [property: JsonPropertyName("recommended_emg_source_key")] string? RecommendedEmgSourceKey,
    [property: JsonPropertyName("predicted_modality_mode")] string? PredictedModalityMode,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings);

public sealed record SleepReviewDto(
    [property: JsonPropertyName("original_digest")] string OriginalDigest,
    [property: JsonPropertyName("first_epoch")] int FirstEpoch,
    [property: JsonPropertyName("end_exclusive")] int EndExclusive,
    [property: JsonPropertyName("corrections")] Dictionary<int, string> Corrections);

public sealed record SleepStagingRequest(
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("eeg_channel")] string? EegChannel = null,
    [property: JsonPropertyName("eog_source_key")] string? EogSourceKey = null,
    [property: JsonPropertyName("emg_source_key")] string? EmgSourceKey = null,
    [property: JsonPropertyName("review")] SleepReviewDto? Review = null);

public sealed record SleepStagingEpochDto(
    [property: JsonPropertyName("epoch_index")] int EpochIndex,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("stage")] string Stage,
    [property: JsonPropertyName("confidence")] double Confidence,
    [property: JsonPropertyName("probabilities")] IReadOnlyDictionary<string, double> Probabilities,
    [property: JsonPropertyName("quality_flags")] string[]? QualityFlags = null,
    [property: JsonPropertyName("original_stage")] string? OriginalStage = null);

public sealed record SleepStagingStatisticsDto(
    [property: JsonPropertyName("epoch_count")] int EpochCount,
    [property: JsonPropertyName("epoch_duration_s")] double EpochDurationSeconds,
    [property: JsonPropertyName("tib_min")] double TibMinutes,
    [property: JsonPropertyName("spt_min")] double? SptMinutes,
    [property: JsonPropertyName("tst_min")] double TstMinutes,
    [property: JsonPropertyName("waso_min")] double? WasoMinutes,
    [property: JsonPropertyName("sleep_efficiency_pct")] double SleepEfficiencyPct,
    [property: JsonPropertyName("sleep_maintenance_efficiency_pct")] double? SleepMaintenanceEfficiencyPct,
    [property: JsonPropertyName("sleep_onset_latency_min")] double? SleepOnsetLatencyMinutes,
    [property: JsonPropertyName("rem_latency_min")] double? RemLatencyMinutes,
    [property: JsonPropertyName("stage_durations_min")] IReadOnlyDictionary<string, double> StageDurationsMinutes,
    [property: JsonPropertyName("stage_percentages")] IReadOnlyDictionary<string, double> StagePercentages);

public sealed record SleepStagingProvenanceDto(
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("engine_name")] string EngineName,
    [property: JsonPropertyName("engine_version")] string EngineVersion,
    [property: JsonPropertyName("lightgbm_version")] string? LightGbmVersion,
    [property: JsonPropertyName("classifier_model_id")] string ClassifierModelId,
    [property: JsonPropertyName("classifier_sha256")] string ClassifierSha256,
    [property: JsonPropertyName("modality_mode")] string ModalityMode,
    [property: JsonPropertyName("eeg_channel")] string EegChannel,
    [property: JsonPropertyName("eeg_source_key")] string EegSourceKey,
    [property: JsonPropertyName("eog_channel")] string? EogChannel,
    [property: JsonPropertyName("eog_source_key")] string? EogSourceKey,
    [property: JsonPropertyName("eog_channel_role")] string? EogChannelRole,
    [property: JsonPropertyName("emg_channel")] string? EmgChannel,
    [property: JsonPropertyName("emg_source_key")] string? EmgSourceKey,
    [property: JsonPropertyName("montage_id")] string? MontageId,
    [property: JsonPropertyName("analysis_reference")] string? AnalysisReference,
    [property: JsonPropertyName("source_sha256")] string SourceSha256,
    [property: JsonPropertyName("signal_view_sha256")] string? SignalViewSha256,
    [property: JsonPropertyName("role_fingerprint")] string? RoleFingerprint,
    [property: JsonPropertyName("sampling_rate_hz")] double SamplingRateHz,
    [property: JsonPropertyName("signal_unit")] string SignalUnit,
    [property: JsonPropertyName("epoch_count")] int EpochCount,
    [property: JsonPropertyName("trailing_unscored_s")] double TrailingUnscoredSeconds,
    [property: JsonPropertyName("preprocessing_note")] string PreprocessingNote,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("median_std_uv")] Dictionary<string, double>? MedianStd = null,
    [property: JsonPropertyName("calibration")] string[]? Calibration = null);

public sealed record SleepStagingResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("epochs")] IReadOnlyList<SleepStagingEpochDto> Epochs,
    [property: JsonPropertyName("statistics")] SleepStagingStatisticsDto Statistics,
    [property: JsonPropertyName("provenance")] SleepStagingProvenanceDto Provenance,
    [property: JsonPropertyName("execution_snapshot")] AnalysisExecutionSnapshotDto? ExecutionSnapshot = null,
    [property: JsonPropertyName("staging_digest")] string? StagingDigest = null,
    [property: JsonPropertyName("review")] SleepReviewDto? Review = null);

public sealed record SleepMicrostructureRequest(
    [property: JsonPropertyName("staging")] SleepStagingRequest Staging,
    [property: JsonPropertyName("staging_digest")] string StagingDigest,
    [property: JsonPropertyName("artifact_rejection")] ArtifactRejectionConfigPayload? ArtifactRejection = null);

public sealed record SleepMicrostructureEventDto(
    [property: JsonPropertyName("kind")] string Kind,
    [property: JsonPropertyName("stage")] string Stage,
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("peak_s")] double PeakSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("duration_s")] double DurationSeconds,
    [property: JsonPropertyName("amplitude_uv")] double AmplitudeUv,
    [property: JsonPropertyName("frequency_hz")] double? FrequencyHz,
    [property: JsonPropertyName("negative_peak_uv")] double? NegativePeakUv,
    [property: JsonPropertyName("slope_uv_per_s")] double? SlopeUvPerS)
{
    public string KindText => Kind == "spindle" ? "纺锤波" : "慢波";
}

public sealed record SleepMicrostructureSummaryDto(
    [property: JsonPropertyName("kind")] string Kind,
    [property: JsonPropertyName("stage")] string Stage,
    [property: JsonPropertyName("event_count")] int EventCount,
    [property: JsonPropertyName("valid_minutes")] double ValidMinutes,
    [property: JsonPropertyName("density_per_min")] double? DensityPerMinute,
    [property: JsonPropertyName("mean_duration_s")] double? MeanDurationSeconds,
    [property: JsonPropertyName("mean_amplitude_uv")] double? MeanAmplitudeUv)
{
    public string KindText => Kind == "spindle" ? "纺锤波" : "慢波";
    public string DensityText => DensityPerMinute switch
    {
        null => "无有效时长",
        > 0 and < 0.001 => "<0.001 个/分钟",
        double value => $"{value:0.###} 个/分钟"
    };
}

public sealed record SleepMicrostructureResponse(
    [property: JsonPropertyName("staging_digest")] string StagingDigest,
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("sampling_rate_hz")] double SamplingRateHz,
    [property: JsonPropertyName("scored_duration_s")] double ScoredDurationSeconds,
    [property: JsonPropertyName("engine_version")] string EngineVersion,
    [property: JsonPropertyName("events")] IReadOnlyList<SleepMicrostructureEventDto> Events,
    [property: JsonPropertyName("summaries")] IReadOnlyList<SleepMicrostructureSummaryDto> Summaries,
    [property: JsonPropertyName("isolated_rejections")] bool Isolated = false);
