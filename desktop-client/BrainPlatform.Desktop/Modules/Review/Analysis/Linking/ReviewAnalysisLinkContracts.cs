using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public static class ReviewLinkFeatureGate
{
    public static bool IsCrossPanelLinkingEnabled { get; set; } = true;
}

[Flags]
public enum LinkFieldScope
{
    None = 0,
    TimeWindow = 1,
    FrequencyBand = 2,
    FocusChannel = 4,
    All = TimeWindow | FrequencyBand | FocusChannel,
}

public enum LinkApplyMode
{
    ApplyOnce,
    FollowSource,
}

public enum LinkFieldResolutionStatus
{
    Applied,
    Independent,
    Unsupported,
    Blocked,
}

public enum LinkTargetDecision
{
    ReuseResult,
    UpdateDisplayOnly,
    RecomputeRequired,
    Blocked,
}

public sealed record ReviewLinkedWindow(
    double StartSeconds,
    double EndSeconds,
    long? StartSample,
    long? EndSample,
    double SamplingRateHz,
    string OriginDescription)
{
    public double DurationSeconds => StartSample is long first && EndSample is long stop &&
        SamplingRateHz > 0 && first / SamplingRateHz == StartSeconds && stop / SamplingRateHz == EndSeconds
        ? Math.Max(0d, (stop - first) / SamplingRateHz) : Math.Max(0d, EndSeconds - StartSeconds);
    public bool IsValid => double.IsFinite(StartSeconds) && double.IsFinite(EndSeconds) && EndSeconds > StartSeconds && StartSeconds >= 0.0d;
    public string RangeLabel => $"{StartSeconds:0.00####}–{EndSeconds:0.00####} s ({DurationSeconds:0.0#####} s)";

    internal ReviewLinkedWindow MoveToCursor(double cursor, double recordingDuration) =>
        ReviewWindowResolver.MoveToCursor(this, cursor, recordingDuration);

    internal ReviewLinkedWindow OnSampleGrid() => ReviewWindowResolver.Align(this);
}

public sealed record ReviewLinkedBand(
    string? BandId,
    double? LowHz,
    double? HighHz,
    double? PeakCenterHz,
    string Purpose,
    string Label)
{
    public bool HasExplicitBounds =>
        LowHz is double lo && HighHz is double hi && double.IsFinite(lo) && double.IsFinite(hi) && hi > lo;

    public bool IsPeakCandidateOnly => PeakCenterHz is double pk && double.IsFinite(pk) && !HasExplicitBounds;
}

public sealed record ReviewAnalysisLinkSnapshot(
    long Revision,
    string RecordingId,
    string SourceSha256,
    string MontageId,
    string SelectedReference,
    string PreprocessingIdentity,
    string SourcePanelId,
    string SourcePanelTitle,
    ReviewLinkedWindow Window,
    ReviewLinkedBand? Band,
    string? FocusChannel,
    IReadOnlyList<string> EffectiveChannels,
    string InputDigest,
    string SchemaVersion = "review-link-snapshot-v1")
{
    public static string ComputeInputDigest(
        string recordingId,
        string sourceSha256,
        string montageId,
        string selectedReference,
        string preprocessingIdentity,
        ReviewLinkedWindow window,
        ReviewLinkedBand? band,
        string? focusChannel,
        IReadOnlyList<string> effectiveChannels)
    {
        var canonical = new Dictionary<string, object?>
        {
            ["schema_version"] = "review-link-snapshot-v1",
            ["recording_id"] = recordingId,
            ["source_sha256"] = sourceSha256,
            ["montage_id"] = montageId,
            ["selected_reference"] = selectedReference,
            ["preprocessing_identity"] = preprocessingIdentity,
            ["start_s"] = Math.Round(window.StartSeconds, 6),
            ["end_s"] = Math.Round(window.EndSeconds, 6),
            ["start_sample"] = window.StartSample,
            ["end_sample"] = window.EndSample,
            ["band_id"] = band?.BandId,
            ["low_hz"] = band?.LowHz is double lo ? Math.Round(lo, 6) : null,
            ["high_hz"] = band?.HighHz is double hi ? Math.Round(hi, 6) : null,
            ["peak_center_hz"] = band?.PeakCenterHz is double pk ? Math.Round(pk, 6) : null,
            ["focus_channel"] = focusChannel,
            ["effective_channels"] = effectiveChannels,
        };
        var json = JsonSerializer.Serialize(canonical);
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(json))).ToLowerInvariant();
    }
}

public sealed record LinkFieldOutcome(
    string FieldName,
    LinkFieldResolutionStatus Status,
    string EffectiveSummary,
    string Reason);

public sealed record ReviewLinkTargetRuntimeInfo(
    string TargetPanelId,
    string DisplayName,
    bool IsOpen,
    bool HasExistingResult,
    double RecordingDurationSeconds,
    bool IsScientificInputBlocked,
    string? ScientificBlockReason,
    IReadOnlyList<string> AvailableChannels,
    IReadOnlyList<string> CorticalChannels,
    IReadOnlyList<string> ExcludedChannels,
    double? CurrentLockedStartSeconds,
    double? CurrentLockedEndSeconds,
    string? CurrentBandId,
    double? CurrentLowHz,
    double? CurrentHighHz,
    string? CurrentFocusChannel,
    string? LastInputDigest,
    double SlidingWindowSeconds = 10.0d,
    double SlidingStepSeconds = 5.0d,
    bool SourceLocalizationGateAvailable = true,
    string? SourceLocalizationGateReason = null);

public sealed record ReviewLinkTargetPreview(
    string TargetPanelId,
    string TargetDisplayName,
    LinkTargetDecision Decision,
    IReadOnlyList<LinkFieldOutcome> Outcomes,
    string SummaryLine,
    bool CanApply,
    string? BlockingReason,
    ReviewLinkedWindow? EffectiveWindow,
    ReviewLinkedBand? EffectiveBand,
    string? EffectiveFocusChannel,
    string TargetInputDigest)
{
    internal LinkFieldScope AppliedScope =>
        (EffectiveWindow is null ? LinkFieldScope.None : LinkFieldScope.TimeWindow) |
        (EffectiveBand is null ? LinkFieldScope.None : LinkFieldScope.FrequencyBand) |
        (string.IsNullOrWhiteSpace(EffectiveFocusChannel) ? LinkFieldScope.None : LinkFieldScope.FocusChannel);

    public string DecisionLabel => Decision switch
    {
        LinkTargetDecision.ReuseResult => "沿用已有结果",
        LinkTargetDecision.UpdateDisplayOnly => "仅更新显示",
        LinkTargetDecision.RecomputeRequired => "应用并重算",
        LinkTargetDecision.Blocked => "不可用 / 已阻断",
        _ => "未知",
    };

    public string FormatBandLabel() => EffectiveBand is null
        ? "沿用目标独立频段"
        : EffectiveBand.HasExplicitBounds
            ? string.Create(CultureInfo.InvariantCulture, $"{EffectiveBand.LowHz:0.##}–{EffectiveBand.HighHz:0.##} Hz")
            : EffectiveBand.Label;
}

public sealed record ReviewTargetLinkState(
    string TargetPanelId,
    bool IsLinked,
    string SourcePanelId,
    string SourcePanelTitle,
    LinkApplyMode ApplyMode,
    LinkFieldScope FollowScope,
    long AppliedRevision,
    bool FrozenBySourceClose,
    ReviewLinkedWindow? LockedWindow,
    ReviewLinkedBand? LockedBand,
    string? FocusChannel,
    string? LastInputDigest,
    string SummaryText,
    IReadOnlyList<LinkFieldOutcome> Outcomes)
{
    public string? SourceInputDigest { get; init; }
    public bool HasLockedTime => LockedWindow is not null;
    internal bool FollowsTime => IsLinked && !FrozenBySourceClose && HasLockedTime &&
        ApplyMode == LinkApplyMode.FollowSource && FollowScope.HasFlag(LinkFieldScope.TimeWindow);
    public bool HasLockedBand => LockedBand is not null;
    public bool HasLockedChannel => !string.IsNullOrWhiteSpace(FocusChannel);
}
