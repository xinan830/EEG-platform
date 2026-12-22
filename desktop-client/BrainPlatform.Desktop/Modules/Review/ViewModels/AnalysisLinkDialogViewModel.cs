using System.Collections.ObjectModel;
using System.Globalization;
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
        $"{snapshot.Window.RangeLabel} · 参考 {snapshot.SelectedReference} · 有效通道 {snapshot.EffectiveChannels.Count} 导" +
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
    public bool FollowSource { get => followSource; set => SetProperty(ref followSource, value); }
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

    public async Task ApplySelectedAsync()
    {
        if (!string.IsNullOrEmpty(OverrideError)) return;
        var chosen = Targets.Where(t => t.IsSelected && t.CanApply).Select(t => t.Preview).ToArray();
        if (chosen.Length == 0) return;
        var windowChanged = linkTime &&
            (Math.Abs(snapshot.Window.StartSeconds - original.Window.StartSeconds) > 1e-6 ||
             Math.Abs(snapshot.Window.EndSeconds - original.Window.EndSeconds) > 1e-6);
        var bandChanged = linkBand && !Equals(snapshot.Band, original.Band);
        var sourceOverrideScope =
            (windowChanged ? LinkFieldScope.TimeWindow : LinkFieldScope.None) |
            (bandChanged ? LinkFieldScope.FrequencyBand : LinkFieldScope.None);
        if (sourceOverrideScope != LinkFieldScope.None)
            await review.ApplySourcePanelOverrideAsync(snapshot, sourceOverrideScope);
        var mode = followSource ? LinkApplyMode.FollowSource : LinkApplyMode.ApplyOnce;
        await review.ApplyLinkBatchAsync(snapshot, chosen, mode, RequestedScope);
    }

    private void RebuildPreviews(bool initial = false)
    {
        var prevSelected = Targets.Where(t => t.IsSelected).Select(t => t.TargetPanelId).ToHashSet(StringComparer.Ordinal);
        OverrideError = string.Empty;

        ReviewLinkedWindow? winOverride = null;
        if (double.TryParse(startSecondsText, NumberStyles.Float, CultureInfo.InvariantCulture, out var s) &&
            double.TryParse(endSecondsText, NumberStyles.Float, CultureInfo.InvariantCulture, out var e) &&
            double.IsFinite(e) && e > s && s >= 0.0d && e <= review.DurationSeconds &&
            e * original.Window.SamplingRateHz < long.MaxValue)
        {
            var sfreq = snapshot.Window.SamplingRateHz;
            winOverride = s == original.Window.StartSeconds && e == original.Window.EndSeconds ? original.Window : new(s, e, sfreq > 0 ? checked((long)Math.Floor(s * sfreq)) : null,
                sfreq > 0 ? checked((long)Math.Floor(e * sfreq)) : null, sfreq, "用户显式调整区间");
        }
        else
        {
            OverrideError = "时间区间必须满足 0 ≤ 开始 < 结束。";
        }

        ReviewLinkedBand? bandOverride = original.Band;
        if (!string.IsNullOrWhiteSpace(bandLowHzText) || !string.IsNullOrWhiteSpace(bandHighHzText))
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
