using System.Globalization;

namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public sealed class ReviewAnalysisLinkCoordinator
{
    private readonly Dictionary<string, ReviewTargetLinkState> targetStates = new(StringComparer.Ordinal);
    internal ReviewLinkDispatchState Dispatch { get; } = new();

    internal ReviewTimeControl TimeControl(ReviewTargetLinkState? state) => state switch
    {
        not { HasLockedTime: true } => ReviewTimeControl.Independent,
        { FrozenBySourceClose: true } => ReviewTimeControl.Frozen,
        _ when IsCursorDriven(state) => ReviewTimeControl.MainCursor,
        { FollowsTime: true } => ReviewTimeControl.FollowSource,
        _ => ReviewTimeControl.Locked
    };

    private long revisionCounter;
    private int programmaticSyncDepth;

    public string? ActiveSourcePanelId { get; private set; }
    public ReviewAnalysisLinkSnapshot? LastSnapshot { get; private set; }
    public long CurrentRevision => Volatile.Read(ref revisionCounter);
    public bool IsProgrammaticSyncActive => Volatile.Read(ref programmaticSyncDepth) > 0;

    public long NextRevision() => Interlocked.Increment(ref revisionCounter);

    public IDisposable BeginProgrammaticSync()
    {
        Interlocked.Increment(ref programmaticSyncDepth);
        return new SyncScope(this);
    }

    public ReviewTargetLinkState? GetTargetState(string targetPanelId) =>
        targetStates.TryGetValue(targetPanelId, out var state) ? state : null;

    internal bool IsMovingSource(string id) =>
        GetTargetState(id) is { SourcePanelId: var source, HasLockedTime: true, FrozenBySourceClose: false } &&
        source == id && targetStates.Values.Any(s => s.FollowsTime && s.SourcePanelId == id);

    internal string? CursorSessionOwner { get; set; }

    internal bool IsCursorDriven(ReviewTargetLinkState state) =>
        state.SourcePanelId == CursorSessionOwner ||
        (state.FollowsTime || state.TargetPanelId == state.SourcePanelId) && IsMovingSource(state.SourcePanelId);

    internal string BannerFor(ReviewTargetLinkState state)
    {
        if (IsCursorDriven(state))
            return BuildSummaryText(state.SourcePanelTitle, state.ApplyMode, state.LockedWindow, state.LockedBand,
                state.FocusChannel, frozen: false, moving: true);
        return state.SummaryText;
    }

    public IReadOnlyDictionary<string, ReviewTargetLinkState> SnapshotAllStates() =>
        new Dictionary<string, ReviewTargetLinkState>(targetStates, StringComparer.Ordinal);

    public IReadOnlyList<ReviewLinkTargetPreview> Preview(
        ReviewAnalysisLinkSnapshot snapshot,
        IEnumerable<string> targetPanelIds,
        Func<string, ReviewLinkTargetRuntimeInfo> runtimeProvider,
        LinkFieldScope requestedScope = LinkFieldScope.All)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        ArgumentNullException.ThrowIfNull(targetPanelIds);
        ArgumentNullException.ThrowIfNull(runtimeProvider);

        var results = new List<ReviewLinkTargetPreview>();
        foreach (var targetId in targetPanelIds)
        {
            if (string.Equals(targetId, snapshot.SourcePanelId, StringComparison.Ordinal)) continue;
            var runtime = runtimeProvider(targetId);
            results.Add(ReviewLinkCapabilities.EvaluateTarget(targetId, snapshot, runtime, requestedScope));
        }
        return results;
    }

    // Only live follow edges participate. A one-off time lock never propagates changes.
    public bool WouldCreateCycle(string source, string target)
    {
        while (source != target)
        {
            if (!targetStates.TryGetValue(source, out var state) || !state.IsLinked ||
                state.FrozenBySourceClose || state.FollowScope == LinkFieldScope.None) return false;
            source = state.SourcePanelId;
        }
        return true;
    }

    public ReviewTargetLinkState Apply(
        ReviewAnalysisLinkSnapshot snapshot,
        ReviewLinkTargetPreview preview,
        LinkApplyMode mode,
        LinkFieldScope followScope)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        ArgumentNullException.ThrowIfNull(preview);
        if (!preview.CanApply || preview.AppliedScope == LinkFieldScope.None)
            throw new InvalidOperationException(preview.BlockingReason ?? "当前预览不可应用。");

        followScope &= preview.AppliedScope;
        if (followScope == LinkFieldScope.None) mode = LinkApplyMode.ApplyOnce;
        if (mode == LinkApplyMode.FollowSource && followScope != LinkFieldScope.None &&
            WouldCreateCycle(snapshot.SourcePanelId, preview.TargetPanelId))
            throw new InvalidOperationException("持续跟随会形成循环，请先解除已有跟随。");
        var rev = NextRevision();
        ActiveSourcePanelId = snapshot.SourcePanelId;
        LastSnapshot = snapshot;

        var effectiveFollow = mode == LinkApplyMode.FollowSource ? followScope : LinkFieldScope.None;
        var summary = BuildSummaryText(snapshot.SourcePanelTitle, mode, preview.EffectiveWindow, preview.EffectiveBand, preview.EffectiveFocusChannel, frozen: false);
        var state = new ReviewTargetLinkState(
            TargetPanelId: preview.TargetPanelId,
            IsLinked: true,
            SourcePanelId: snapshot.SourcePanelId,
            SourcePanelTitle: snapshot.SourcePanelTitle,
            ApplyMode: mode,
            FollowScope: effectiveFollow,
            AppliedRevision: rev,
            FrozenBySourceClose: false,
            LockedWindow: preview.EffectiveWindow,
            LockedBand: preview.EffectiveBand,
            FocusChannel: preview.EffectiveFocusChannel,
            LastInputDigest: preview.TargetInputDigest,
            SummaryText: summary,
            Outcomes: preview.Outcomes) { SourceInputDigest = snapshot.InputDigest };
        targetStates[preview.TargetPanelId] = state;
        return state;
    }

    public ReviewTargetLinkState? UnlinkField(string targetPanelId, LinkFieldScope field)
    {
        if (!targetStates.TryGetValue(targetPanelId, out var current)) return null;

        var nextFollow = current.FollowScope & ~field;
        var nextWindow = field.HasFlag(LinkFieldScope.TimeWindow) ? null : current.LockedWindow;
        var nextBand = field.HasFlag(LinkFieldScope.FrequencyBand) ? null : current.LockedBand;
        var nextChannel = field.HasFlag(LinkFieldScope.FocusChannel) ? null : current.FocusChannel;

        if (nextWindow is null && nextBand is null && string.IsNullOrWhiteSpace(nextChannel) && nextFollow == LinkFieldScope.None)
        {
            targetStates.Remove(targetPanelId);
            return null;
        }

        var next = current with
        {
            SourceInputDigest = null,
            LastInputDigest = null,
            FollowScope = nextFollow,
            LockedWindow = nextWindow,
            LockedBand = nextBand,
            FocusChannel = nextChannel,
            AppliedRevision = NextRevision(),
            SummaryText = BuildSummaryText(current.SourcePanelTitle, current.ApplyMode, nextWindow, nextBand, nextChannel, current.FrozenBySourceClose),
        };
        targetStates[targetPanelId] = next;
        return next;
    }

    public void UnlinkTarget(string targetPanelId)
    {
        if (targetStates.Remove(targetPanelId))
            NextRevision();
    }

    public IReadOnlyList<ReviewTargetLinkState> OnSourcePanelClosed(string sourcePanelId)
    {
        var updated = new List<ReviewTargetLinkState>();
        foreach (var (targetId, state) in targetStates.ToArray())
        {
            if (!string.Equals(state.SourcePanelId, sourcePanelId, StringComparison.Ordinal)) continue;
            var frozen = state with
            {
                FollowScope = LinkFieldScope.None,
                FrozenBySourceClose = true,
                AppliedRevision = NextRevision(),
                SummaryText = BuildSummaryText(state.SourcePanelTitle, state.ApplyMode, state.LockedWindow, state.LockedBand, state.FocusChannel, frozen: true),
            };
            targetStates[targetId] = frozen;
            updated.Add(frozen);
        }
        if (string.Equals(ActiveSourcePanelId, sourcePanelId, StringComparison.Ordinal))
        {
            ActiveSourcePanelId = null;
            LastSnapshot = null;
        }
        return updated;
    }

    public void OnTargetPanelClosed(string targetPanelId) => UnlinkTarget(targetPanelId);

    public void ResetSession()
    {
        Dispatch.Reset();
        targetStates.Clear();
        ActiveSourcePanelId = null;
        LastSnapshot = null;
        NextRevision();
    }

    public static bool TryBuildPeakBoundedBand(
        double peakCenterHz, double lowHz, double highHz, out ReviewLinkedBand? band, out string error)
    {
        band = null;
        if (!double.IsFinite(lowHz) || !double.IsFinite(highHz) || lowHz <= 0.0d || highHz <= lowHz)
        {
            error = "频段上下界必须满足 0 < 低频 < 高频。";
            return false;
        }
        if (peakCenterHz < lowHz || peakCenterHz > highHz)
        {
            error = string.Create(CultureInfo.InvariantCulture, $"边界 [{lowHz:0.##}, {highHz:0.##}] Hz 必须包含候选峰 {peakCenterHz:0.##} Hz。");
            return false;
        }
        error = string.Empty;
        var label = string.Create(CultureInfo.InvariantCulture, $"峰值 {peakCenterHz:0.##} Hz ({lowHz:0.##}–{highHz:0.##} Hz)");
        band = new ReviewLinkedBand(null, lowHz, highHz, peakCenterHz, "bandpass", label);
        return true;
    }

    private static string BuildSummaryText(
        string sourceTitle, LinkApplyMode mode, ReviewLinkedWindow? win, ReviewLinkedBand? band, string? channel, bool frozen,
        bool moving = false)
    {
        var parts = new List<string>();
        if (win is not null) parts.Add(win.RangeLabel);
        if (band is not null) parts.Add(band.Label);
        if (!string.IsNullOrWhiteSpace(channel)) parts.Add($"焦点 {channel}");
        var suffix = frozen ? "来源已关闭(冻结)" : moving ? "跟随主游标" :
            mode == LinkApplyMode.FollowSource ? "跟随来源" : "已锁定";
        return $"{sourceTitle} → {string.Join(" · ", parts)}（{suffix}）";
    }

    private sealed class SyncScope(ReviewAnalysisLinkCoordinator owner) : IDisposable
    {
        private int disposed;
        public void Dispose()
        {
            if (Interlocked.Exchange(ref disposed, 1) == 0)
                Interlocked.Decrement(ref owner.programmaticSyncDepth);
        }
    }
}
