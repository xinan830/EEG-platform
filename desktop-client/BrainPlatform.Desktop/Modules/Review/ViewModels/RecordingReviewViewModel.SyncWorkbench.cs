using System.Globalization;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private SyncWorkbenchLayout? activeSyncLayout;
    private long syncGeneration;
    public string? SyncLayoutWarning { get; private set; }
    private readonly SyncWorkbenchLayoutStore syncLayoutStore = new();

    public SyncWorkbenchLayout? ActiveSyncLayout => activeSyncLayout;

    public async Task ApplyDefaultSyncWorkbenchAsync()
    {
        if (!IsCrossPanelLinkingEnabled) return;
        await RestoreSyncLayoutAsync(SyncWorkbenchLayout.CreateDefaultFourPanelPreset());
    }

    public (bool Saved, string? Error) SaveCurrentSyncLayout(string name, SyncWorkbenchLayoutStore? store = null)
    {
        var states = LinkCoordinator.SnapshotAllStates();
        var sourceId = LinkCoordinator.ActiveSourcePanelId ?? "psd";
        var panelIds = OpenAnalysisSlots
            .Select(s => s.AlgorithmId)
            .Where(ReviewLinkCapabilities.IsLinkablePanel)
            .Where(id => Session == null || Session.Members.Contains(id))
            .Distinct(StringComparer.Ordinal)
            .ToArray();
        if (panelIds.Length == 0)
            return (false, "请先打开需要保存的分析面板。");
        if (panelIds.Contains(SourceLocalizationPanelId) &&
            !SourceLocalizationAnalysis.TryGetRequestedBand(out _, out _, out _, out var error))
            return (false, error);

        if (!panelIds.Contains(sourceId)) sourceId = panelIds[0];
        // A one-off application from a follower must not turn that follower into its own parent.
        while (states.TryGetValue(sourceId, out var upstream) && upstream.FollowScope != LinkFieldScope.None)
            sourceId = upstream.SourcePanelId;
        var configs = panelIds.Select(pid =>
        {
            states.TryGetValue(pid, out var st);
            var slot = GetOpenSlot(pid)!;
            var band = st?.LockedBand ?? ResolveSourceBand(pid);
            var span = st?.LockedWindow?.DurationSeconds ??
                (TryGetLinkedDurationOption(pid, out var duration) ? duration : ResolveSourceWindow(pid, slot).DurationSeconds);
            var channel = ResolveSourceFocusChannel(pid);
            return new SyncWorkbenchPanelConfig(
                PanelId: pid,
                DisplayMode: pid switch
                {
                    "psd" => PsdAnalysis.IsTopomapSelected ? "topomap" : "spectrum",
                    "rbp" => RbpAnalysis.IsTopomapSelected ? "power_topomap" : "stacked",
                    "connectivity" => ConnectivityAnalysis.SelectedView == "连接矩阵" ? "static_matrix" : "glass",
                    "source_localization" => SourceLocalizationAnalysis.SelectedFrameIndex == SourceLocalizationBandOptions.MeanSummaryIndex
                        ? "template_3d_mean" : "template_3d_rms",
                    _ => "default"
                },
                FollowScope: st?.FollowScope ?? LinkFieldScope.None,
                IsLocked: st?.LockedWindow is not null && !st.FollowScope.HasFlag(LinkFieldScope.TimeWindow),
                WindowSpanS: span > 0 ? span : null,
                BandId: pid == MicrostatesPanelId ? MicrostatesAnalysis.SelectedBandpass : band?.BandId,
                FollowCursor: slot.SupportsWindowCursorControl ? slot.FollowCursor : null,
                PsdScope: pid != "psd" ? null : (slot.UnlockedPsdScope ?? PsdAnalysis.SelectedScope) ==
                    PsdReviewAnalysisViewModel.ScopeWindow ? "window" : "summary",
                FocusChannel: string.IsNullOrWhiteSpace(channel) ? null : channel,
                CustomLowHz: band?.BandId == "custom" ? band.LowHz : null,
                CustomHighHz: band?.BandId == "custom" ? band.HighHz : null,
                FollowSourcePanelId: st is { FollowScope: not LinkFieldScope.None } ? st.SourcePanelId : null)
            {
                SessionIndependentBand = Session == null ? null : independentSessionBands.Contains(pid),
                SpecparamFitRange = pid == SpecparamPanelId ? SpecparamAnalysis.SelectedFreqRangeId : null
            };
        }).ToArray();

        var layout = new SyncWorkbenchLayout(
            SchemaVersion: SyncWorkbenchLayout.CurrentSchemaVersion,
            LayoutId: $"user-{DateTime.UtcNow:yyyyMMddHHmmss}",
            Name: string.IsNullOrWhiteSpace(name) ? "自定义同步工作台" : name.Trim(),
            TimeSourcePanelId: sourceId,
            OptionalBandId: Session is { } session ? session.Band : ResolveSourceBand(sourceId)?.BandId,
            Panels: configs) { SessionFollow = Session?.Follow };
        var result = (store ?? syncLayoutStore).Save(layout);
        if (result.Saved) activeSyncLayout = layout;
        return result;
    }

    public async Task<SyncWorkbenchLoadResult> RestoreSavedSyncLayoutAsync(SyncWorkbenchLayoutStore? store = null)
    {
        var result = (store ?? syncLayoutStore).Load();
        if (result.FallbackToIndependentPanels || result.Layout is null)
        {
            await ResetToIndependentPanelsAsync();
            return result;
        }
        await RestoreSyncLayoutAsync(result.Layout);
        return result;
    }

    public async Task RestoreSyncLayoutAsync(SyncWorkbenchLayout layout)
    {
        var (ok, reason) = layout.ValidateSafe();
        SyncLayoutWarning = null;
        if (!ok || !IsCrossPanelLinkingEnabled || analysisRecording is null)
        {
            await ResetToIndependentPanelsAsync();
            SyncLayoutWarning = reason ?? "请先打开录音并启用跨面板联动。";
            return;
        }

        // Prior preset files carried the span but did not explicitly lock the source.
        if (layout.LayoutId == "preset-four-panel-sync-v1" && layout.TimeSourcePanelId == "psd")
            layout = layout with { Panels = layout.Panels.Select(c => c.PanelId == "psd" && c.WindowSpanS == 20
                ? c with { IsLocked = true } : c).ToArray() };
        await ResetAllAnalysisLinksAsync(layout.Panels.Select(p => p.PanelId).ToHashSet(StringComparer.Ordinal));
        var generation = syncGeneration;
        var recording = analysisRecording;
        bool Current() => generation == syncGeneration && recording == analysisRecording;
        activeSyncLayout = layout;
        var source = layout.Panels.Single(p => p.PanelId == layout.TimeSourcePanelId);
        var legacyTimeGroup = layout.Panels.Count > 1 && source.IsLocked &&
            layout.Panels.All(p => p.PanelId == source.PanelId ||
                (p.FollowScope.HasFlag(LinkFieldScope.TimeWindow) &&
                 !p.FollowScope.HasFlag(LinkFieldScope.FocusChannel)));
        if (layout.SessionFollow.HasValue || legacyTimeGroup)
        {
            await RestoreSessionLayoutAsync(layout, source);
            return;
        }
        var failures = new List<string>();
        var accepted = new HashSet<string>(StringComparer.Ordinal);
        foreach (var cfg in layout.InDependencyOrder())
        {
            if (!Current()) return;
            try
            {
                if (layout.ParentOf(cfg) is { } parent && (!accepted.Contains(parent) || !HasAcceptedLinkSource(parent)))
                    throw new InvalidOperationException("来源结果未就绪，未应用联动");
                var oldChannel = ResolveSourceFocusChannel(cfg.PanelId);
                var independent = !cfg.IsLocked && cfg.FollowScope == LinkFieldScope.None;
                var useOwnBand = independent || !cfg.FollowScope.HasFlag(LinkFieldScope.FrequencyBand);
                using (LinkCoordinator.BeginProgrammaticSync())
                    RestoreCalculationInputs(cfg, useOwnBand, independent);
                var changedChannel = oldChannel != ResolveSourceFocusChannel(cfg.PanelId);
                if (cfg.PanelId is "rbp" or "stft" && changedChannel && GetOpenSlot(cfg.PanelId) is { } existing)
                    existing.IsStale = true;
                if (independent)
                {
                    var slot = GetOpenSlot(cfg.PanelId);
                    if (slot is null) await OpenAnalysisAsync(cfg.PanelId);
                    else if (slot.IsStale && !slot.SupportsWindowCursorControl)
                        await PrepareSlotAsync(slot, analysisLifetime.Token);
                    else if (slot.SupportsWindowCursorControl && (slot.IsStale || !HasCurrentWindowInputs(slot)))
                        await RefreshWindowedSlotForCursorAsync(slot);
                    if (!Current()) return;
                    await RestorePanelDisplayAsync(cfg, true);
                    if (!Current()) return;
                    accepted.Add(cfg.PanelId);
                    continue;
                }
                var scope = cfg.FollowScope;
                var parentId = layout.ParentOf(cfg) ?? cfg.PanelId;
                var window = ResolveSourceWindow(parentId, GetOpenSlot(parentId));
                if (cfg.IsLocked && cfg.WindowSpanS is double span)
                {
                    if (span > DurationSeconds) throw new InvalidOperationException("锁定窗超过录音长度");
                    window = ReviewWindowResolver.FromCursor(PositionSeconds, span, DurationSeconds, window.SamplingRateHz)
                        with { OriginDescription = "布局锁定窗" };
                    scope |= LinkFieldScope.TimeWindow;
                }
                var band = scope.HasFlag(LinkFieldScope.FrequencyBand)
                    ? ResolveSourceBand(parentId) ?? throw new InvalidOperationException("来源频段需重新选择") : null;
                var snapshot = CaptureLinkSnapshot(parentId, window, band);
                var preview = ReviewLinkCapabilities.EvaluateTarget(
                    cfg.PanelId, snapshot, BuildTargetRuntimeInfo(cfg.PanelId), scope);
                if (!preview.CanApply) throw new InvalidOperationException(preview.BlockingReason ?? "当前条件不可联动");
                var mode = cfg.FollowScope == LinkFieldScope.None ? LinkApplyMode.ApplyOnce : LinkApplyMode.FollowSource;
                await ApplyLinkBatchAsync(snapshot, [preview], mode, cfg.FollowScope);
                if (!Current()) return;
                await RestorePanelDisplayAsync(cfg, !scope.HasFlag(LinkFieldScope.FrequencyBand));
                if (!Current()) return;
                accepted.Add(cfg.PanelId);
            }
            catch (Exception ex)
            {
                if (!Current()) return;
                // A failed applied window remains retryable under the same lock.
                if (GetOpenSlot(cfg.PanelId) is not { DispatchFailed: true })
                    LinkCoordinator.UnlinkTarget(cfg.PanelId);
                failures.Add($"{cfg.PanelId}：{ex.Message}");
                if (cfg == source) { await ResetToIndependentPanelsAsync(); break; }
            }
        }
        SyncLayoutWarning = failures.Count == 0 ? null : string.Join("；", failures);
        RefreshAllSlotLinkBanners();
    }

    private void RestoreCalculationInputs(SyncWorkbenchPanelConfig cfg, bool useOwnBand, bool independent)
    {
        if (cfg.PanelId == SpecparamPanelId && cfg.SpecparamFitRange is { } range)
        {
            if (!SpecparamAnalysis.FreqRangeOptions.Any(option => option.Id == range))
                throw new InvalidOperationException("FOOOF 拟合范围需重新选择。");
            SpecparamAnalysis.SelectedFreqRangeId = range;
        }
        if (cfg.PanelId == "psd" && cfg.PsdScope is { } scope)
            PsdAnalysis.SelectedScope = scope == "window" ? PsdReviewAnalysisViewModel.ScopeWindow :
                PsdReviewAnalysisViewModel.ScopeSummary;
        if (!cfg.FollowScope.HasFlag(LinkFieldScope.FocusChannel) && cfg.FocusChannel is { } channel)
        {
            var channels = BuildTargetRuntimeInfo(cfg.PanelId).AvailableChannels;
            if (cfg.PanelId is "psd" or SpecparamPanelId or EntropyPanelId)
                channel = ResearchChannelSelection.MatchDisplayElectrode(channels, channel)!;
            var selected = channels.FirstOrDefault(c => string.Equals(c, channel, StringComparison.OrdinalIgnoreCase))
                ?? throw new InvalidOperationException($"当前导联方案缺少 {channel}，请重新选择通道");
            switch (cfg.PanelId)
            {
                case "psd": PsdAnalysis.SelectedChannel = selected; break;
                case "rbp": RbpParameters.Channel = selected; break;
                case "stft": StftParameters.Channel = selected; break;
                case SpecparamPanelId: SpecparamAnalysis.SelectedChannel = selected; break;
                case EntropyPanelId: EntropyAnalysis.SelectedChannel = selected; break;
                case PacPanelId: PacAnalysis.SelectedChannel = selected; break;
            }
        }
        if (useOwnBand && cfg.BandId == "custom" && cfg.PanelId is "psd" or "rbp")
        {
            var bandRange = cfg.PanelId == "psd" ? PsdAnalysis.CustomBand : RbpAnalysis.CustomBand;
            bandRange.Restore(cfg.CustomLowHz ?? double.NaN, cfg.CustomHighHz ?? double.NaN);
            if (cfg.PanelId == "psd") PsdAnalysis.SelectedTopomapBandId = "custom";
            else RbpAnalysis.SelectedTopomapBandId = "custom";
        }
        else if (useOwnBand && cfg.BandId == "custom")
        {
            var low = cfg.CustomLowHz?.ToString("R", CultureInfo.InvariantCulture);
            var high = cfg.CustomHighHz?.ToString("R", CultureInfo.InvariantCulture);
            if (!SourceLocalizationBandOptions.TryParseCustomBand(low, high, out _, out _, out var error))
                throw new InvalidOperationException(error);
            SourceLocalizationAnalysis.SelectedBandId = "custom";
            SourceLocalizationAnalysis.CustomLowHzText = low!;
            SourceLocalizationAnalysis.CustomHighHzText = high!;
        }
        else if (useOwnBand && cfg.BandId is { } band)
        {
            var supported = cfg.PanelId switch
            {
                SourceLocalizationPanelId => SourceLocalizationBandOptions.Presets.Any(p => !p.IsCustom && p.Id == band),
                MicrostatesPanelId => band is "2-20" or "1-40",
                _ => MapStandardBand(band) is not null
            };
            if (!supported) throw new InvalidOperationException("频段需重新选择");
            if (cfg.PanelId == "psd") PsdAnalysis.SelectedTopomapBandId = band;
            else if (cfg.PanelId == "rbp") RbpAnalysis.SelectedTopomapBandId = band;
            else SetWindowPanelBand(cfg.PanelId, band);
        }
        if ((independent || (!cfg.IsLocked && !cfg.FollowScope.HasFlag(LinkFieldScope.TimeWindow))) &&
            cfg.WindowSpanS is double span && TryMatchPanelDuration(cfg.PanelId, span, out var matched))
            SetLinkedDurationOption(cfg.PanelId, matched);
    }

    private async Task RestorePanelDisplayAsync(SyncWorkbenchPanelConfig cfg, bool independentBand)
    {
        var slot = GetOpenSlot(cfg.PanelId) ?? throw new InvalidOperationException("面板无法打开");
        if (slot.DispatchFailed) throw new InvalidOperationException(slot.DispatchNotice);
        using (LinkCoordinator.BeginProgrammaticSync())
        {
            if (slot.SupportsWindowCursorControl && cfg.FollowCursor is bool follow) slot.FollowCursor = follow;
            RestoreDisplayOptions(cfg, independentBand);
        }
        if (cfg.PanelId == "psd")
        {
            if (!HasLockedWindow("psd") && PsdAnalysis.IsWindowScopeSelected && slot.Binding is { RunId: not null } binding)
                await binding.LoadAtSecondsAsync(PositionSeconds);
            else if (PsdAnalysis.IsTopomapSelected)
                slot.PendingTopomap = RefreshPsdTopomapAsync(slot);
            else CancelTopomapRequest(slot);
            PsdAnalysis.RefreshDisplayedSpectrum();
        }
        await slot.PendingTopomap;
        if (!HasAcceptedLinkSource(cfg.PanelId))
            throw new InvalidOperationException(SourceFailureMessage(cfg.PanelId));
    }

    private void RestoreDisplayOptions(SyncWorkbenchPanelConfig cfg, bool independentBand)
    {
        var band = independentBand ? cfg.BandId : null;
        switch (cfg.PanelId)
        {
            case "psd":
                PsdAnalysis.SelectedView = cfg.DisplayMode == "topomap" ? "脑电地形图" : "频谱";
                if (band != null) PsdAnalysis.SelectedTopomapBandId = band;
                break;
            case "rbp":
                RbpAnalysis.SelectedChart = cfg.DisplayMode == "stacked" ? "堆叠历史图" : "脑电地形图";
                if (band != null) RbpAnalysis.SelectedTopomapBandId = band;
                break;
            case "connectivity":
                ConnectivityAnalysis.SelectedView = cfg.DisplayMode == "static_matrix" ? "连接矩阵" : "3D 玻璃脑";
                break;
            case "source_localization":
                SourceLocalizationAnalysis.SelectedFrameIndex = cfg.DisplayMode == "template_3d_mean"
                    ? SourceLocalizationBandOptions.MeanSummaryIndex : SourceLocalizationBandOptions.RmsSummaryIndex;
                break;
        }
    }

    public Task ResetToIndependentPanelsAsync() => ResetAllAnalysisLinksAsync();

    /// <summary>Guard against exporting panels produced under mismatched input revisions.</summary>
    public bool CanExportSynchronizedBatch(IEnumerable<string> panelIds)
    {
        if (Session is { } session) return CanExportSession(session, panelIds);
        var source = LinkCoordinator.LastSnapshot;
        if (source is null || source.RecordingId != analysisRecording?.Id ||
            source.SourceSha256 != analysisRecording.SourceSha256 || Preprocessing.AreScientificInputsBlocked ||
            GetOpenSlot(source.SourcePanelId) is not { } sourceSlot || !CanFreezeDisplayedResult(sourceSlot) ||
            CaptureLinkSnapshot(source.SourcePanelId).InputDigest != source.InputDigest) return false;
        var ids = panelIds.Distinct(StringComparer.Ordinal).ToArray();
        if (ids.Length < 2 || !ids.Contains(source.SourcePanelId)) return false;
        foreach (var pid in ids)
        {
            if (pid == source.SourcePanelId) continue;
            var state = LinkCoordinator.GetTargetState(pid);
            if (state is not { IsLinked: true, FrozenBySourceClose: false } ||
                state.SourceInputDigest != source.InputDigest || state.SourcePanelId != source.SourcePanelId ||
                state.LockedWindow is null || GetOpenSlot(pid) is not { } target || !CanFreezeDisplayedResult(target) ||
                target.AppliedResultDigest is null || target.AppliedResultDigest != state.LastInputDigest)
                return false;
            var actual = ResolveSourceWindow(pid, GetOpenSlot(pid));
            if (Math.Abs(actual.StartSeconds - source.Window.StartSeconds) > 1e-6 ||
                Math.Abs(actual.EndSeconds - source.Window.EndSeconds) > 1e-6) return false;
        }
        return true;
    }
}
