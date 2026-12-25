using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>One immutable selection per recording. Members never supply each other's results.</summary>
internal sealed record ReviewSession(ReviewLinkedWindow Window, bool Follow,
    IReadOnlyList<string> Members, string? Band, string InputKey);

public sealed partial class RecordingReviewViewModel
{
    internal const string SessionOwner = "全局分析";
    internal ReviewSession? Session { get; private set; }
    internal event Action<double, double>? SessionRangeRequested;
    internal void SelectSessionRange(double a, double b) =>
        SessionRangeRequested?.Invoke(Math.Min(a, b), Math.Max(a, b));

    private string sessionNotice = "";
    public bool HasSession => Session != null;
    public string SessionNotice => sessionNotice;
    private readonly Dictionary<string, long> sessionTokens = new();
    private long sessionToken;
    // Preserve the accepted spectrum on detach. Return to browsing on the next navigation.
    private readonly HashSet<string> detachedSpectra = [];

    private readonly HashSet<string> independentSessionBands = [];
    private readonly HashSet<string> pendingMembers = [];
    private string Progress => Session is { } s
        ? $"{s.Members.Count - pendingMembers.Count}/{s.Members.Count} 已返回" : "";
    public string SessionLabel => Session is { } s
        ? $"{Progress} · {s.Window.RangeLabel} · {(s.Follow ? "跟随游标" : "固定区间")}"
        : "选择分析区间与算法";

    private void PublishSession(ReviewSession? selection, string notice = "")
    {
        if (selection == null)
        {
            sessionTokens.Clear();
            independentSessionBands.Clear();
            pendingMembers.Clear();
        }
        Session = selection;
        LinkCoordinator.CursorSessionOwner = selection?.Follow == true ? SessionOwner : null;
        sessionNotice = notice;
        RaisePropertyChanged(nameof(HasSession));
        RaisePropertyChanged(nameof(SessionLabel));
        RaisePropertyChanged(nameof(SessionNotice));
    }

    private bool RemoveMember(string id)
    {
        detachedSpectra.Remove(id);
        if (Session is not { } s || !s.Members.Contains(id)) return false;
        sessionTokens.Remove(id);
        independentSessionBands.Remove(id);
        pendingMembers.Remove(id);
        var rest = s.Members.Where(p => p != id).ToArray();
        PublishSession(rest.Length == 0 ? null : s with { Members = rest });
        return true;
    }

    internal async Task EndSessionAsync()
    {
        if (Session is not { } s) return;
        await Task.WhenAll(s.Members.Select(UnlinkTargetAsync));
    }

    internal async Task PrepareSessionAsync()
    {
        if (analysisRecording == null)
            await EnsureBackendRecordingForPreprocessingAsync(analysisLifetime.Token);
        analysisLifetime.Token.ThrowIfCancellationRequested();
    }

    internal ReviewAnalysisLinkSnapshot SessionSnapshot(double start, double end, string? band)
    {
        if (!IsCrossPanelLinkingEnabled || analysisRecording is null || isDisposing)
            throw new InvalidOperationException("请先打开录音并启用联动。");
        var window = new ReviewLinkedWindow(start, end, null, null, AnalysisSampleRate, SessionOwner);
        if (!window.IsValid || end > DurationSeconds || !window.OnSampleGrid().IsValid)
            throw new InvalidOperationException($"请在 0–{DurationSeconds:0.###} 秒内选择有效区间。");
        return CaptureLinkSnapshot(SessionOwner, window, band is null ? null : MapStandardBand(band));
    }

    private async Task RefreshPendingSessionAsync()
    {
        if (Session is not { } current || isDisposing) return;
        var dirty = new HashSet<string>();
        foreach (var id in current.Members)
            if (GetOpenSlot(id) is { IsClosed: false } slot && pendingAnalysisRefreshes.Remove(slot, out var revision)
                && revision == slot.ConfigurationRevision) dirty.Add(id);
        if (dirty.Count == 0 || Preprocessing.AreScientificInputsBlocked) return;
        try
        {
            await ApplySessionAsync(current.Window.StartSeconds, current.Window.EndSeconds, current.Follow,
                current.Members, current.Band, navigate: false, refresh: dirty);
        }
        catch (OperationCanceledException) when (analysisLifetime.IsCancellationRequested) { }
        catch (Exception error)
        {
            if (ReferenceEquals(Session, current)) PublishSession(current, error.Message);
        }
    }

    internal ReviewLinkTargetPreview[] SessionPreview(ReviewAnalysisLinkSnapshot snapshot, IEnumerable<string> ids,
        IReadOnlySet<string>? restoredBands = null)
    {
        var scope = LinkFieldScope.TimeWindow;
        if (snapshot.Band is not null) scope |= LinkFieldScope.FrequencyBand;
        var independent = restoredBands ?? (Session?.Band == snapshot.Band?.BandId ? independentSessionBands : null);
        return ids.Select(id => ReviewLinkCapabilities.EvaluateTarget(id, snapshot, BuildTargetRuntimeInfo(id),
            independent?.Contains(id) == true
                ? LinkFieldScope.TimeWindow : scope)).ToArray();
    }

    internal async Task ApplySessionAsync(double start, double end, bool follow, IEnumerable<string> ids,
        string? band, bool navigate = true, IReadOnlySet<string>? restoredBands = null,
        IReadOnlySet<string>? refresh = null)
    {
        var members = ids.Distinct().ToArray();
        if (band != null && MapStandardBand(band) == null)
            throw new InvalidOperationException("该频段不能作为共享频段，请选择各自设置。");
        await PrepareSessionAsync();
        if (members.Any(id => !ReviewLinkCapabilities.IsLinkablePanel(id)))
            throw new InvalidOperationException("包含不支持区间联动的面板。");
        var snapshot = SessionSnapshot(start, end, band);
        var plans = SessionPreview(snapshot, members, restoredBands);
        var valid = plans.Where(p => p.CanApply && p.EffectiveWindow != null).ToArray();
        var blocked = plans.Except(valid).ToArray();
        var reason = string.Join("；", blocked.Select(p => $"{p.TargetDisplayName}：{p.BlockingReason ?? "不支持精确区间"}"));
        if (refresh == null && valid.Length == 0)
            throw new InvalidOperationException(reason.Length > 0 ? reason : "请选择算法。");

        if (follow && navigate && IsPlaying)
        {
            using (LinkCoordinator.BeginProgrammaticSync()) TogglePlayback();
        }
        var previous = Session;
        if (previous?.Band != band || restoredBands != null) independentSessionBands.Clear();
        // Temporary input restrictions must not silently detach members from an existing session.
        var active = refresh == null ? valid.Select(p => p.TargetPanelId).ToArray() : members;
        if (refresh != null)
            foreach (var plan in blocked)
                GetOpenSlot(plan.TargetPanelId)?.ReportInputBlock(plan.BlockingReason ?? "当前联动输入不可用");
        detachedSpectra.ExceptWith(active);
        var next = new ReviewSession(snapshot.Window, follow, Array.AsReadOnly(active), band, snapshot.InputDigest);
        var removed = previous?.Members.Except(active).ToArray() ?? [];
        var releases = removed.Select(UnlinkTargetAsync).ToArray();
        if (restoredBands != null) independentSessionBands.UnionWith(active.Where(restoredBands.Contains));
        PublishSession(next, reason);
        var requests = valid.Where(p => previous?.InputKey != next.InputKey ||
            refresh?.Contains(p.TargetPanelId) == true ||
            !previous.Members.Contains(p.TargetPanelId) ||
            GetOpenSlot(p.TargetPanelId) is not { IsClosed: false, DispatchFailed: false } slot ||
            pendingAnalysisRefreshes.ContainsKey(slot) ||
            (!CanFreezeDisplayedResult(slot) && !slot.IsPanelLoading && !pendingMembers.Contains(p.TargetPanelId))).ToArray();
        foreach (var plan in requests) pendingMembers.Add(plan.TargetPanelId);
        RaisePropertyChanged(nameof(SessionLabel));
        var jobs = requests.Select(p => RunMemberAsync(snapshot, p)).ToArray();
        RefreshWaveformLinkHighlight();
        if (follow && navigate && ReferenceEquals(Session, next))
        {
            await SeekWaveformForLinkAsync(snapshot.Window.EndSeconds);
        }
        await Task.WhenAll(jobs.Concat(releases));
        if (!ReferenceEquals(Session, next)) return;
        var failed = active.Where(id => GetOpenSlot(id) is not { DispatchFailed: false }).ToArray();
        PublishSession(next, failed.Length == 0 ? reason : $"{reason} 未完成：{string.Join("、", failed)}，可重试");
        RefreshAllSlotLinkBanners();
    }

    private async Task RunMemberAsync(ReviewAnalysisLinkSnapshot snapshot, ReviewLinkTargetPreview plan)
    {
        var id = plan.TargetPanelId;
        // A manual edit or cursor move can supersede the queued configuration refresh.
        if (GetOpenSlot(id) is { } slot) pendingAnalysisRefreshes.Remove(slot);
        var token = sessionTokens[id] = ++sessionToken;
        try { await ApplyLinkBatchAsync(snapshot, [plan], LinkApplyMode.ApplyOnce, LinkFieldScope.None); }
        catch (OperationCanceledException) { }
        catch (Exception ex)
        {
            if (sessionTokens.GetValueOrDefault(id) == token)
                GetOpenSlot(plan.TargetPanelId)?.ReportDispatchFailure(ex.Message);
        }
        finally
        {
            if (sessionTokens.GetValueOrDefault(id) == token)
            {
                pendingMembers.Remove(id);
                RaisePropertyChanged(nameof(SessionLabel));
            }
        }
    }

    private async Task RestoreSessionLayoutAsync(SyncWorkbenchLayout layout, SyncWorkbenchPanelConfig first)
    {
        try
        {
            if (first.WindowSpanS is not double span || span > DurationSeconds ||
                layout.Panels.Any(p => p.WindowSpanS.HasValue && p.WindowSpanS != span))
                throw new InvalidOperationException("会话窗长冲突或超过录音，请重新选择。");
            var window = ReviewWindowResolver.FromCursor(PositionSeconds, span, DurationSeconds, AnalysisSampleRate);
            // Early session layouts persisted the actual band but not the member override flag.
            var independent = layout.Panels.Where(p => p.SessionIndependentBand ??
                (layout.SessionFollow.HasValue && layout.OptionalBandId != null &&
                 p.BandId != null && p.BandId != layout.OptionalBandId && p.PanelId != MicrostatesPanelId))
                .Select(p => p.PanelId).ToHashSet();
            using (LinkCoordinator.BeginProgrammaticSync())
                foreach (var cfg in layout.Panels)
                {
                    var channel = ResolveSourceFocusChannel(cfg.PanelId);
                    RestoreCalculationInputs(cfg, cfg.FollowScope == LinkFieldScope.None || independent.Contains(cfg.PanelId), false);
                    if (cfg.PanelId is "rbp" or "stft" && channel != ResolveSourceFocusChannel(cfg.PanelId) &&
                        GetOpenSlot(cfg.PanelId) is { } slot) slot.IsStale = true;
                }
            await ApplySessionAsync(window.StartSeconds, window.EndSeconds, layout.SessionFollow ?? true,
                layout.Panels.Select(p => p.PanelId), layout.OptionalBandId, false, restoredBands: independent);
            if (activeSyncLayout != layout || Session is not { } restored) return;
            foreach (var config in layout.Panels)
            {
                if (Session != restored) return;
                if (restored.Members.Contains(config.PanelId))
                    await RestorePanelDisplayAsync(config, LinkCoordinator.GetTargetState(config.PanelId)?.LockedBand == null);
            }
        }
        catch (Exception error) { SyncLayoutWarning = error.Message; }
    }

    // Panel-local recomputations do not pass through ApplyLinkBatchAsync. Reconcile only
    // accepted results whose request still matches the current inputs and session window.
    private void ReconcileSessionResult(Analysis.ReviewAnalysisCardViewModel slot)
    {
        var id = slot.AlgorithmId;
        if (isDisposing || Session is not { } current || !current.Members.Contains(id) ||
            LinkCoordinator.GetTargetState(id) is not { SourcePanelId: SessionOwner, LockedWindow: { } window } state ||
            window.StartSample != current.Window.StartSample || window.EndSample != current.Window.EndSample ||
            !CanFreezeDisplayedResult(slot)) return;

        // Dropping frequency ownership invalidates the old field digest, not the time lock.
        if (state.SourceInputDigest == null && independentSessionBands.Contains(id) && !state.HasLockedBand)
        {
            var snapshot = SessionSnapshot(window.StartSeconds, window.EndSeconds, current.Band);
            if (snapshot.InputDigest != current.InputKey) return;
            var plan = SessionPreview(snapshot, [id]).Single();
            if (!plan.CanApply || plan.EffectiveWindow == null || plan.EffectiveBand != null) return;
            state = LinkCoordinator.Apply(snapshot, plan, LinkApplyMode.ApplyOnce, LinkFieldScope.None);
            slot.RefreshLinkState(state);
        }
        if (state.SourceInputDigest == current.InputKey) slot.AppliedResultDigest = state.LastInputDigest;
    }

    private bool CanExportSession(ReviewSession selection, IEnumerable<string> panelIds)
    {
        var ids = panelIds.Distinct().ToArray();
        if (ids.Length < 2 || Preprocessing.AreScientificInputsBlocked || analysisRecording == null ||
            CaptureLinkSnapshot(SessionOwner, selection.Window, selection.Band == null ? null :
                MapStandardBand(selection.Band)).InputDigest != selection.InputKey) return false;
        foreach (var id in ids)
        {
            if (!selection.Members.Contains(id) ||
                GetOpenSlot(id) is not { AppliedResultDigest: { } digest } slot ||
                !CanFreezeDisplayedResult(slot) ||
                LinkCoordinator.GetTargetState(id) is not { } state ||
                state.SourceInputDigest != selection.InputKey || state.LastInputDigest != digest) return false;
            var actual = ResolveSourceWindow(id, slot).OnSampleGrid();
            if (actual.StartSample != selection.Window.StartSample || actual.EndSample != selection.Window.EndSample)
                return false;
        }
        return true;
    }

    private async Task RetryDetachedSpectrumAsync(Analysis.ReviewAnalysisCardViewModel slot)
    {
        try { await RebindLinkedRunAsync(slot); }
        catch (OperationCanceledException) { }
        catch (Exception error) { if (!slot.IsClosed) slot.ReportDispatchFailure(error.Message); }
    }

    private async Task AdvanceSessionAsync()
    {
        if (Session is not { Follow: true } s) return;
        var w = s.Window.MoveToCursor(PositionSeconds, DurationSeconds);
        if (w.StartSample == s.Window.StartSample && w.EndSample == s.Window.EndSample &&
            s.Members.All(id => GetOpenSlot(id) is { } slot && (CanFreezeDisplayedResult(slot) || slot.IsPanelLoading))) return;
        try { await ApplySessionAsync(w.StartSeconds, w.EndSeconds, true, s.Members, s.Band, false); }
        catch (Exception ex) { if (Session == s) PublishSession(s, ex.Message); }
    }
}
