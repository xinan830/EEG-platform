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
            .Select(s => s.SourceAlgorithmId)
            .Where(ReviewLinkCapabilities.IsLinkablePanel)
            .Distinct(StringComparer.Ordinal)
            .ToArray();
        if (panelIds.Length == 0)
            panelIds = ["psd", "rbp", "source_localization", "connectivity"];

        if (!panelIds.Contains(sourceId)) sourceId = panelIds[0];
        var configs = panelIds.Select(pid =>
        {
            states.TryGetValue(pid, out var st);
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
                WindowSpanS: st?.LockedWindow?.DurationSeconds ?? ResolveSourceWindow(pid, GetOpenSlot(pid)).DurationSeconds,
                BandId: st?.LockedBand?.BandId ?? ResolveSourceBand(pid)?.BandId);
        }).ToArray();

        var layout = new SyncWorkbenchLayout(
            SchemaVersion: SyncWorkbenchLayout.CurrentSchemaVersion,
            LayoutId: $"user-{DateTime.UtcNow:yyyyMMddHHmmss}",
            Name: string.IsNullOrWhiteSpace(name) ? "自定义同步工作台" : name.Trim(),
            TimeSourcePanelId: sourceId,
            OptionalBandId: ResolveSourceBand(sourceId)?.BandId,
            Panels: configs);
        activeSyncLayout = layout;
        return (store ?? syncLayoutStore).Save(layout);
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

        await ResetAllAnalysisLinksAsync();
        var generation = syncGeneration;
        var recording = analysisRecording;
        bool Current() => generation == syncGeneration && recording == analysisRecording;
        activeSyncLayout = layout;
        var source = layout.Panels.Single(p => p.PanelId == layout.TimeSourcePanelId);
        var failures = new List<string>();
        using var sync = LinkCoordinator.BeginProgrammaticSync();
        foreach (var cfg in layout.Panels.OrderByDescending(p => p == source))
        {
            if (!Current()) return;
            try
            {
                if (cfg == source || (!cfg.IsLocked && cfg.FollowScope == LinkFieldScope.None))
                {
                    if (GetOpenSlot(cfg.PanelId) is null) await OpenAnalysisAsync(cfg.PanelId);
                    if (!Current()) return;
                    if (GetOpenSlot(cfg.PanelId) is null) throw new InvalidOperationException("面板无法打开");
                    RestorePanelDisplay(cfg, true);
                    continue;
                }
                var scope = cfg.FollowScope;
                var window = ResolveSourceWindow(source.PanelId, GetOpenSlot(source.PanelId));
                if (cfg.IsLocked && cfg.WindowSpanS is double span)
                {
                    if (span > DurationSeconds) throw new InvalidOperationException("锁定窗超过录音长度");
                    var start = Math.Clamp(PositionSeconds - span / 2, 0, DurationSeconds - span);
                    window = new(start, start + span, null, null, window.SamplingRateHz, "布局锁定窗");
                    scope |= LinkFieldScope.TimeWindow;
                }
                var id = scope.HasFlag(LinkFieldScope.FrequencyBand) ? layout.OptionalBandId : cfg.BandId;
                var band = id is null ? null : MapStandardBand(id) ?? throw new InvalidOperationException("频段需重新选择");
                var snapshot = CaptureLinkSnapshot(source.PanelId, window, band);
                var preview = ReviewLinkCapabilities.EvaluateTarget(
                    cfg.PanelId, snapshot, BuildTargetRuntimeInfo(cfg.PanelId), scope);
                if (!preview.CanApply) throw new InvalidOperationException(preview.BlockingReason ?? "当前条件不可联动");
                var mode = cfg.FollowScope == LinkFieldScope.None ? LinkApplyMode.ApplyOnce : LinkApplyMode.FollowSource;
                var state = LinkCoordinator.Apply(snapshot, preview, mode, cfg.FollowScope);
                await ApplyLinkStateToTargetSlotAsync(snapshot, preview, state);
                if (!Current()) return;
                if (GetOpenSlot(cfg.PanelId) is null) throw new InvalidOperationException("目标面板无法打开");
                RestorePanelDisplay(cfg, !scope.HasFlag(LinkFieldScope.FrequencyBand));
                RefreshSlotLinkBanner(cfg.PanelId, state);
            }
            catch (Exception ex)
            {
                if (!Current()) return;
                LinkCoordinator.UnlinkTarget(cfg.PanelId);
                failures.Add($"{cfg.PanelId}：{ex.Message}");
                if (cfg == source) { await ResetToIndependentPanelsAsync(); break; }
            }
        }
        SyncLayoutWarning = failures.Count == 0 ? null : string.Join("；", failures);
        RefreshAllSlotLinkBanners();
    }

    private void RestorePanelDisplay(SyncWorkbenchPanelConfig cfg, bool independentBand)
    {
        var band = independentBand ? cfg.BandId : null;
        if (band is not null && MapStandardBand(band) is null) throw new InvalidOperationException("频段需重新选择");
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
                if (band != null) ConnectivityAnalysis.SelectedBand = band;
                if (!cfg.FollowScope.HasFlag(LinkFieldScope.TimeWindow) && cfg.WindowSpanS is double seconds)
                    ConnectivityAnalysis.SelectedWindowSeconds = seconds;
                break;
            case "source_localization":
                if (band != null) SourceLocalizationAnalysis.SelectedBandId = band;
                SourceLocalizationAnalysis.SelectedFrameIndex = cfg.DisplayMode == "template_3d_mean"
                    ? SourceLocalizationBandOptions.MeanSummaryIndex : SourceLocalizationBandOptions.RmsSummaryIndex;
                break;
        }
    }

    public Task ResetToIndependentPanelsAsync() => ResetAllAnalysisLinksAsync();

    /// <summary>Guard against exporting panels produced under mismatched input revisions.</summary>
    public bool CanExportSynchronizedBatch(IEnumerable<string> panelIds)
    {
        var source = LinkCoordinator.LastSnapshot;
        if (source is null || source.RecordingId != analysisRecording?.Id ||
            source.SourceSha256 != analysisRecording.SourceSha256 || Preprocessing.AreScientificInputsBlocked ||
            GetOpenSlot(source.SourcePanelId) is not { IsClosed: false, IsStale: false }) return false;
        var ids = panelIds.Distinct(StringComparer.Ordinal).ToArray();
        if (ids.Length < 2 || !ids.Contains(source.SourcePanelId)) return false;
        foreach (var pid in ids)
        {
            if (pid == source.SourcePanelId) continue;
            var state = LinkCoordinator.GetTargetState(pid);
            if (state is not { IsLinked: true, FrozenBySourceClose: false } ||
                state.SourceInputDigest != source.InputDigest || state.SourcePanelId != source.SourcePanelId ||
                state.LockedWindow is null || !BuildTargetRuntimeInfo(pid).HasExistingResult)
                return false;
            var actual = ResolveSourceWindow(pid, GetOpenSlot(pid));
            if (Math.Abs(actual.StartSeconds - source.Window.StartSeconds) > 1e-6 ||
                Math.Abs(actual.EndSeconds - source.Window.EndSeconds) > 1e-6) return false;
        }
        return true;
    }
}
