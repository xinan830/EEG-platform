using System.Collections.ObjectModel;
using System.Globalization;
using BrainPlatform.Desktop.Shared.Mvvm;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed class LinkTargetPreviewItem : ObservableObject
{
    private bool isSelected;

    public LinkTargetPreviewItem(ReviewLinkTargetPreview preview, bool defaultSelected)
    {
        Preview = preview;
        isSelected = defaultSelected && preview.CanApply;
    }

    public ReviewLinkTargetPreview Preview { get; }
    public string TargetPanelId => Preview.TargetPanelId;
    public string TargetDisplayName => Preview.TargetDisplayName;
    public string DecisionLabel => Preview.DecisionLabel;
    public bool CanApply => Preview.CanApply;
    public string SummaryLine => Preview.SummaryLine;
    public IReadOnlyList<LinkFieldOutcome> Outcomes => Preview.Outcomes;
    public bool IsBlocked => !Preview.CanApply;

    public string BadgeBackground => Preview.Decision switch
    {
        LinkTargetDecision.RecomputeRequired => "#EFF6FF",
        LinkTargetDecision.UpdateDisplayOnly => "#ECFEFF",
        LinkTargetDecision.ReuseResult => "#ECFDF5",
        _ => "#FEF2F2",
    };

    public string BadgeForeground => Preview.Decision switch
    {
        LinkTargetDecision.RecomputeRequired => "#1D4ED8",
        LinkTargetDecision.UpdateDisplayOnly => "#0E7490",
        LinkTargetDecision.ReuseResult => "#047857",
        _ => "#B91C1C",
    };

    public bool IsSelected
    {
        get => isSelected;
        set => SetProperty(ref isSelected, value && CanApply);
    }
}

// Compatibility harness for legacy source-driven layouts; never included in the desktop app.
public sealed class AnalysisLinkDialogViewModel : ObservableObject
{
    private readonly RecordingReviewViewModel review;
    private readonly string sourcePanelId;
    private readonly ReviewAnalysisLinkSnapshot original;
    private ReviewAnalysisLinkSnapshot snapshot;
    private string startSecondsText;
    private string endSecondsText;
    private bool linkTime = true;
    private bool linkBand = true;
    private bool linkChannel = true;
    private bool followSource;
    private double? peakCenterHz;
    private string bandLowHzText = string.Empty;
    private string bandHighHzText = string.Empty;
    private string overrideError = string.Empty;
    private bool canRetrySource;

    public AnalysisLinkDialogViewModel(RecordingReviewViewModel review, string sourcePanelId)
    {
        this.review = review;
        this.sourcePanelId = sourcePanelId;
        original = snapshot = review.CaptureLinkSnapshot(sourcePanelId);
        startSecondsText = snapshot.Window.StartSeconds.ToString("R", CultureInfo.InvariantCulture);
        endSecondsText = snapshot.Window.EndSeconds.ToString("R", CultureInfo.InvariantCulture);
        if (snapshot.Band is { } b)
        {
            peakCenterHz = b.PeakCenterHz;
            if (b.LowHz is double lo) bandLowHzText = lo.ToString("R", CultureInfo.InvariantCulture);
            if (b.HighHz is double hi) bandHighHzText = hi.ToString("R", CultureInfo.InvariantCulture);
        }
        RebuildPreviews(initial: true);
    }

    public ObservableCollection<LinkTargetPreviewItem> Targets { get; } = [];
    public string SourceTitle => snapshot.SourcePanelTitle;
    public string SnapshotSummary =>
        $"{snapshot.Window.RangeLabel} · 参考 {snapshot.SelectedReference} · 候选导联输出 {snapshot.EffectiveChannels.Count} 路（实际入算以各算法返回为准）" +
        (string.IsNullOrWhiteSpace(snapshot.FocusChannel) ? "" : $" · 焦点 {snapshot.FocusChannel}");
    public bool HasPeakCandidate => peakCenterHz.HasValue;
    public string PeakPromptText => peakCenterHz is double pk ? $"候选峰 {pk:0.##} Hz（请确认上下界）：" : "自定义频段边界 (Hz)：";
    public string OverrideError { get => overrideError; private set => SetProperty(ref overrideError, value); }
    public int SelectedApplicableCount => Targets.Count(t => t.IsSelected && t.CanApply);
    public string ApplyButtonText => $"确认应用 ({SelectedApplicableCount})";

    public string StartSecondsText
    {
        get => startSecondsText;
        set { if (SetProperty(ref startSecondsText, value)) RebuildPreviews(); }
    }
    public string EndSecondsText
    {
        get => endSecondsText;
        set { if (SetProperty(ref endSecondsText, value)) RebuildPreviews(); }
    }
    public bool LinkTime { get => linkTime; set { if (SetProperty(ref linkTime, value)) RebuildPreviews(); } }
    public bool LinkBand { get => linkBand; set { if (SetProperty(ref linkBand, value)) RebuildPreviews(); } }
    public bool LinkChannel { get => linkChannel; set { if (SetProperty(ref linkChannel, value)) RebuildPreviews(); } }
    public bool FollowSource { get => followSource; set { if (SetProperty(ref followSource, value)) RebuildPreviews(); } }
    public string BandLowHzText
    {
        get => bandLowHzText;
        set { if (SetProperty(ref bandLowHzText, value)) RebuildPreviews(); }
    }
    public string BandHighHzText
    {
        get => bandHighHzText;
        set { if (SetProperty(ref bandHighHzText, value)) RebuildPreviews(); }
    }

    public LinkFieldScope RequestedScope =>
        (linkTime ? LinkFieldScope.TimeWindow : LinkFieldScope.None) |
        (linkBand ? LinkFieldScope.FrequencyBand : LinkFieldScope.None) |
        (linkChannel ? LinkFieldScope.FocusChannel : LinkFieldScope.None);

    private LinkFieldScope SourceOverrideScope =>
        (linkTime && (snapshot.Window.StartSeconds != original.Window.StartSeconds ||
                      snapshot.Window.EndSeconds != original.Window.EndSeconds ||
                      review.NeedsLockedSourceRetry(sourcePanelId))
            ? LinkFieldScope.TimeWindow : LinkFieldScope.None) |
        (linkBand && !Equals(snapshot.Band, original.Band) ? LinkFieldScope.FrequencyBand : LinkFieldScope.None);

    private string? ValidateSource()
    {
        if (RequestedScope == LinkFieldScope.None) return "请至少选择一个联动字段。";
        if (linkTime && !SourceOverrideScope.HasFlag(LinkFieldScope.TimeWindow) &&
            !review.HasAcceptedLinkSource(sourcePanelId))
            return "来源尚无有效结果，请先计算或显式指定时间窗。";
        if (SourceOverrideScope == LinkFieldScope.None) return null;
        var preview = ReviewLinkCapabilities.EvaluateTarget(sourcePanelId, snapshot,
            review.BuildTargetRuntimeInfo(sourcePanelId), SourceOverrideScope);
        return preview.CanApply ? null : $"来源面板无法应用。{preview.BlockingReason}";
    }

    public async Task ApplySelectedAsync()
    {
        try { await ApplySelectionCoreAsync(); }
        catch (Exception error)
        {
            canRetrySource = true;
            OverrideError = error is OperationCanceledException
                ? "本次应用已取消，请确认窗口后重试。"
                : $"联动未全部完成：{error.Message} 请检查面板后重试。";
        }
    }

    private async Task ApplySelectionCoreAsync()
    {
        if (canRetrySource)
        {
            canRetrySource = false;
            OverrideError = string.Empty;
        }
        if (!string.IsNullOrEmpty(OverrideError)) return;
        var ids = Targets.Where(t => t.IsSelected && t.CanApply).Select(t => t.TargetPanelId).ToArray();
        if (ids.Length == 0) return;
        var mode = followSource ? LinkApplyMode.FollowSource : LinkApplyMode.ApplyOnce;
        if (ValidateSource() is { } error)
        {
            OverrideError = error;
            return;
        }
        var chosen = review.PreviewLinks(snapshot, ids, RequestedScope);
        if (chosen.FirstOrDefault(p => !p.CanApply) is { } invalid)
        {
            OverrideError = invalid.BlockingReason ?? "目标面板无法应用。";
            return;
        }
        if (followSource && ids.Any(id => review.LinkCoordinator.WouldCreateCycle(sourcePanelId, id)))
        {
            OverrideError = "持续跟随会形成循环，请先解除已有跟随或改为单次应用。";
            return;
        }
        var cursorAtApply = review.PositionSeconds;
        if (SourceOverrideScope != LinkFieldScope.None)
        {
            if (!await review.ApplySourcePanelOverrideAsync(snapshot, SourceOverrideScope))
            {
                canRetrySource = true;
                OverrideError = review.SourceFailureMessage(sourcePanelId);
                return;
            }
            if (linkTime)
            {
                // Re-read the accepted selection, including any incomplete segment tail.
                snapshot = review.CaptureLinkSnapshot(sourcePanelId);
                chosen = review.PreviewLinks(snapshot, ids, RequestedScope);
                if (chosen.FirstOrDefault(p => !p.CanApply) is { } blocked)
                {
                    OverrideError = blocked.BlockingReason ?? "所选区间无法应用到目标面板。";
                    return;
                }
            }
        }
        if (linkTime && (!review.HasAcceptedLinkSource(sourcePanelId) ||
            review.CaptureLinkSnapshot(sourcePanelId).InputDigest != snapshot.InputDigest))
        {
            OverrideError = "来源输入已变化，请重新打开联动窗口。";
            return;
        }
        await review.ApplyLinkBatchAsync(snapshot, chosen, mode, RequestedScope);
        var failed = ids.Where(id => review.GetOpenSlot(id) is { DispatchFailed: true }).ToArray();
        if (failed.Length > 0)
        {
            canRetrySource = true;
            OverrideError = $"以下目标未完成：{string.Join("、", failed)}。请检查面板提示后重试。";
        }
        else if (linkTime && mode == LinkApplyMode.FollowSource && snapshot.Window.IsValid &&
                 review.PositionSeconds == cursorAtApply && !review.IsPlaying &&
                 review.LinkCoordinator.IsMovingSource(sourcePanelId))
        {
            await review.SeekWaveformForLinkAsync(snapshot.Window.EndSeconds);
        }
    }

    private void RebuildPreviews(bool initial = false)
    {
        canRetrySource = false;
        var prevSelected = Targets.Where(t => t.IsSelected).Select(t => t.TargetPanelId).ToHashSet(StringComparer.Ordinal);
        OverrideError = string.Empty;

        ReviewLinkedWindow? winOverride = null;
        if (!linkTime) winOverride = original.Window;
        else if (double.TryParse(startSecondsText, NumberStyles.Float, CultureInfo.InvariantCulture, out var s) &&
            double.TryParse(endSecondsText, NumberStyles.Float, CultureInfo.InvariantCulture, out var e) &&
            double.IsFinite(e) && e > s && s >= 0.0d && e <= review.DurationSeconds &&
            e * original.Window.SamplingRateHz < long.MaxValue)
        {
            var sfreq = snapshot.Window.SamplingRateHz;
            winOverride = s == original.Window.StartSeconds && e == original.Window.EndSeconds ? original.Window : new(s, e, null, null, sfreq, "用户显式调整区间");
        }
        else
        {
            OverrideError = "时间区间必须满足 0 ≤ 开始 < 结束。";
        }

        ReviewLinkedBand? bandOverride = original.Band;
        if (linkBand && (!string.IsNullOrWhiteSpace(bandLowHzText) || !string.IsNullOrWhiteSpace(bandHighHzText)))
        {
            if (double.TryParse(bandLowHzText, NumberStyles.Float, CultureInfo.InvariantCulture, out var lo) &&
                double.TryParse(bandHighHzText, NumberStyles.Float, CultureInfo.InvariantCulture, out var hi) &&
                lo > 0 && hi > lo && double.IsFinite(hi))
            {
                if (peakCenterHz is double pk)
                {
                    if (ReviewAnalysisLinkCoordinator.TryBuildPeakBoundedBand(pk, lo, hi, out var pkBand, out var err))
                        bandOverride = pkBand;
                    else OverrideError = err ?? "峰值不在所选频段内。";
                }
                else if (original.Band?.LowHz != lo || original.Band?.HighHz != hi)
                    bandOverride = new ReviewLinkedBand(null, lo, hi, null, "bandpass", $"{lo:R}–{hi:R} Hz");
            }
            else if (string.IsNullOrEmpty(OverrideError))
            {
                OverrideError = "频段边界必须满足 0 < 低频 < 高频。";
            }
        }

        snapshot = review.CaptureLinkSnapshot(sourcePanelId, winOverride, bandOverride);
        if (linkTime && !snapshot.Window.IsValid) OverrideError = "时间区间未包含可用采样点。";
        if (string.IsNullOrEmpty(OverrideError)) OverrideError = ValidateSource() ?? string.Empty;
        var previews = review.PreviewLinks(snapshot, null, RequestedScope);

        Targets.Clear();
        foreach (var p in previews)
        {
            var shouldSelect = initial
                ? p.TargetPanelId == "source_localization" && p.CanApply
                : prevSelected.Contains(p.TargetPanelId) && p.CanApply;
            var item = new LinkTargetPreviewItem(p, shouldSelect);
            item.PropertyChanged += (_, _) =>
            {
                RaisePropertyChanged(nameof(SelectedApplicableCount));
                RaisePropertyChanged(nameof(ApplyButtonText));
            };
            Targets.Add(item);
        }
        RaisePropertyChanged(nameof(SnapshotSummary));
        RaisePropertyChanged(nameof(SelectedApplicableCount));
        RaisePropertyChanged(nameof(ApplyButtonText));
    }
}
