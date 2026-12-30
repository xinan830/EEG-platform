using System.Collections.ObjectModel;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Rbp;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>RBP-only presentation projection for the Review panel.</summary>
public sealed class RbpReviewAnalysisViewModel : ObservableObject
{
    private RbpResultPreview preview = RbpResultPreview.Parse(null);
    private IReadOnlyList<RbpChannelHistory> channelHistories = [];
    private string statusText = "RBP 尚未准备。";
    private string windowText = "尚未到达分析窗口";
    private string currentWindowRangeText = "分析范围不可用";
    private double cursorSeconds;
    private string? windowSession;
    private bool isFullRunLoaded;
    private TimeRange? fullRunRange;
    private WindowPreviewResponse? appliedResponse;
    private TopomapResponse? topomap;
    private string selectedChart = "堆叠历史图";
    private string selectedTopomapBandId = "";
    private string selectedTopomapPowerType = "relative";
    private double? lockedStartSeconds;
    private double? lockedEndSeconds;
    private bool isLockedRangeExact;

    public IReadOnlyList<RbpBandPoint> Bands => preview.BandsAt(cursorSeconds);
    public IReadOnlyList<RbpWindowPoint> Trend => preview.Windows
        .Where(window => window.EndSeconds <= cursorSeconds + 1e-9).ToArray();
    public IReadOnlyList<RbpChannelHistory> ChannelHistories => channelHistories;
    public ObservableCollection<TopomapBandDisplayItem> TopomapBands { get; } = [];
    public TopomapColorScaleState TopomapColorScales { get; } = new();
    public bool HasResult => IsWindowLocked ? isLockedRangeExact :
        Bands.Any(band => band.Share is not null) || (isFullRunLoaded && preview.Windows.Length > 0);
    public bool IsFullRunLoaded => isFullRunLoaded;
    public double? FullRunVisibleStartSeconds => isFullRunLoaded ? 0d : null;
    public IReadOnlyList<string> ChartOptions => [IsWindowLocked ? "单窗占比图" : "堆叠历史图", "脑电地形图"];
    public string SelectedChart
    {
        get => IsWindowLocked && selectedChart == "堆叠历史图" ? "单窗占比图" : selectedChart;
        set
        {
            if (string.IsNullOrEmpty(value) ||
                !SetProperty(ref selectedChart, value == "单窗占比图" ? "堆叠历史图" : value)) return;
            RaisePropertyChanged(nameof(IsStackedChartSelected));
            RaisePropertyChanged(nameof(IsTopomapSelected));
            RaisePropertyChanged(nameof(IsCustomBand));
            RaisePropertyChanged(nameof(StatusText));
        }
    }
    public bool IsStackedChartSelected => selectedChart == "堆叠历史图";
    public bool IsTopomapSelected => SelectedChart == "脑电地形图";
    public TopomapResponse? Topomap { get => topomap; private set => SetProperty(ref topomap, value); }
    public ReviewBandRange CustomBand { get; } = new();
    public RbpReviewAnalysisViewModel() => CustomBand.Applied += () =>
    {
        RaisePropertyChanged(nameof(SelectedTopomapBandId));
        RaisePropertyChanged(nameof(SelectedTopomapField));
    };
    public bool IsCustomBand => SelectedTopomapBandId == "custom" && IsTopomapSelected;
    public string SelectedFieldId => $"rbp.{SelectedTopomapPowerType}.{(SelectedTopomapBandId == "custom" ? CustomBand.Id : SelectedTopomapBandId)}";
    public IReadOnlyList<TopomapBandOption> TopomapBandOptions { get; } =
    [
        new("", "全部频段"),
        new("delta", "Delta 波"), new("theta", "Theta 波"), new("alpha", "Alpha 波"),
        new("beta", "Beta 波"), new("gamma", "Gamma 波"),
        new("custom", "自定义频段"),
    ];
    public IReadOnlyList<TopomapPowerTypeOption> TopomapPowerTypeOptions { get; } =
    [
        new("relative", "相对功率"), new("absolute", "绝对功率"),
    ];
    public string SelectedTopomapPowerType
    {
        get => selectedTopomapPowerType;
        set
        {
            if (!SetProperty(ref selectedTopomapPowerType, value)) return;
            RaisePropertyChanged(nameof(SelectedTopomapPowerUnit));
            RaisePropertyChanged(nameof(SelectedTopomapField));
        }
    }
    public string SelectedTopomapPowerUnit => SelectedTopomapPowerType == "absolute" ? "uV^2" : "ratio";
    public string SelectedTopomapBandId
    {
        get => selectedTopomapBandId;
        set
        {
            if (!SetProperty(ref selectedTopomapBandId, value)) return;
            RaisePropertyChanged(nameof(IsCustomBand));
            RaisePropertyChanged(nameof(SelectedTopomapField));
            RaisePropertyChanged(nameof(IsAllTopomapBandsSelected));
        }
    }
    public TopomapField? SelectedTopomapField => Topomap?.Fields.FirstOrDefault(item =>
        !string.IsNullOrEmpty(SelectedTopomapBandId) &&
        string.Equals(item.FieldId, SelectedFieldId, StringComparison.OrdinalIgnoreCase));
    public bool IsAllTopomapBandsSelected => string.IsNullOrEmpty(SelectedTopomapBandId);
    public string TopomapWindowText => Topomap is { } map
        ? FormatRange(map.WindowStartSeconds, map.WindowEndSeconds)
        : "分析范围不可用";
    public string TopomapStatusText => Topomap?.Status == "ready" ? $"标准模板位置 · {TopomapWindowText}" :
        Analysis.ReviewInputNotice.ForTopomap(Topomap) ?? "暂无地形图";
    public string StatusText
    {
        get => IsTopomapSelected ? Analysis.ReviewInputNotice.ForTopomap(Topomap) ?? statusText : statusText;
        private set => SetProperty(ref statusText, value);
    }
    public string WindowText { get => windowText; private set => SetProperty(ref windowText, value); }
    public string CurrentWindowRangeText { get => currentWindowRangeText; private set => SetProperty(ref currentWindowRangeText, value); }
    public bool IsWindowLocked => lockedStartSeconds is not null && lockedEndSeconds is not null;
    public (double StartSeconds, double EndSeconds)? CurrentCursorWindowRange { get; private set; }
    public (double StartSeconds, double EndSeconds)? DisplayedWindowRange =>
        IsTopomapSelected && Topomap is { Status: "ready", WindowStartSeconds: double start, WindowEndSeconds: double end } &&
        double.IsFinite(start) && double.IsFinite(end) && start >= 0.0d && end > start
            ? (start, end)
            : CurrentCursorWindowRange;
    private bool linkedCursorDriven;
    internal void SetLinkedCursorDriven(bool value)
    {
        if (linkedCursorDriven == value) return;
        linkedCursorDriven = value;
        RaisePropertyChanged(nameof(LockedWindowText));
    }

    public string LockedWindowText => !IsWindowLocked
        ? string.Empty
        : isLockedRangeExact
            ? $"RBP {(linkedCursorDriven ? "跟随主游标" : "已锁定联动区间")} {FormatRange(lockedStartSeconds, lockedEndSeconds)}"
            : $"RBP 请求区间 {FormatRange(lockedStartSeconds, lockedEndSeconds)}；当前结果范围未能核实，请检查状态";

    public void LockWindow(double startSeconds, double endSeconds)
    {
        if (!double.IsFinite(startSeconds) || !double.IsFinite(endSeconds) || startSeconds < 0 || endSeconds <= startSeconds)
            throw new ArgumentOutOfRangeException(nameof(endSeconds), "RBP 联动区间无效。");
        ClearWindow();
        lockedStartSeconds = startSeconds;
        lockedEndSeconds = endSeconds;
        NotifyLockChanged();
    }

    public void UnlockWindow()
    {
        if (!IsWindowLocked) return;
        ClearWindow();
        lockedStartSeconds = null;
        lockedEndSeconds = null;
        NotifyLockChanged();
    }

    private void NotifyLockChanged()
    {
        isLockedRangeExact = false;
        RaisePropertyChanged(nameof(IsWindowLocked));
        RaisePropertyChanged(nameof(LockedWindowText));
        RaisePropertyChanged(nameof(ChartOptions));
        RaisePropertyChanged(nameof(SelectedChart));
        RaiseChanged();
    }

    public void SetStatus(string value) => StatusText = value;

    public void InitializeChannels(IEnumerable<string> channels)
    {
        var names = channels.Where(channel => !string.IsNullOrWhiteSpace(channel))
            .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        if (channelHistories.Select(history => history.Channel).SequenceEqual(names, StringComparer.OrdinalIgnoreCase)) return;
        channelHistories = names.Select(channel => new RbpChannelHistory(channel, [], RbpResultPreview.BandDefinitions)).ToArray();
        RaisePropertyChanged(nameof(ChannelHistories));
    }

    public void ApplyTopomap(TopomapResponse response)
    {
        if (response is { Fields.Count: > 0 } && !string.IsNullOrEmpty(SelectedTopomapBandId) && !response.Fields.Any(field =>
                string.Equals(field.FieldId, SelectedFieldId, StringComparison.OrdinalIgnoreCase)))
            SelectedTopomapBandId = "";
        SetTopomap(response);
    }

    public bool ApplyTopomapIfAvailable(TopomapResponse? response)
    {
        if (response is null) return false;
        ApplyTopomap(response);
        return response.Status == "ready";
    }

    public void ClearTopomap() => SetTopomap(null);

    private void SetTopomap(TopomapResponse? response)
    {
        Topomap = response;
        TopomapBandDisplayItem.Synchronize(TopomapBands, response?.Fields ?? []);
        RaisePropertyChanged(nameof(SelectedTopomapField));
        RaisePropertyChanged(nameof(TopomapWindowText));
        RaisePropertyChanged(nameof(TopomapStatusText));
        RaisePropertyChanged(nameof(StatusText));
    }

    public void ApplyFullRun(string runId, StructuredPreviewResponse structured, double cursorSeconds)
    {
        TopomapColorScales.Reset();
        preview = RbpResultPreview.FromStructured(structured);
        appliedResponse = null;
        windowSession = runId;
        isFullRunLoaded = true;
        fullRunRange = structured.ActualRange ?? structured.RequestedRange ??
            (preview.Windows.Length > 0
                ? new TimeRange(preview.Windows[0].StartSeconds, preview.Windows[^1].EndSeconds)
                : null);
        channelHistories = RbpHistoryProjection.FromFull(preview.ChannelWindows);
        RaisePropertyChanged(nameof(ChannelHistories));
        RaisePropertyChanged(nameof(IsFullRunLoaded));
        RaisePropertyChanged(nameof(FullRunVisibleStartSeconds));
        UpdateCursor(cursorSeconds);
        StatusText = "";
    }

    public void UpdateCursor(double cursorSeconds)
    {
        if (IsWindowLocked) return;
        this.cursorSeconds = cursorSeconds;
        var latest = preview.Windows.LastOrDefault(window => window.EndSeconds <= cursorSeconds + 1e-9);
        CurrentCursorWindowRange = latest is not null ? (latest.StartSeconds, latest.EndSeconds) : null;
        WindowText = latest is null
            ? "尚未到达分析窗口"
            : $"{latest.StartSeconds:0.###}–{latest.EndSeconds:0.###} s · {latest.State}";
        if (isFullRunLoaded && fullRunRange is { } range)
        {
            var fullText = $"全段 {FormatRange(range.StartSeconds, range.EndSeconds)}";
            CurrentWindowRangeText = latest is not null
                ? $"{fullText} · 当前窗 {FormatRange(latest.StartSeconds, latest.EndSeconds)}"
                : fullText;
        }
        RaiseChanged();
    }

    private void ClearWindow()
    {
        isLockedRangeExact = false;
        TopomapColorScales.Reset();
        preview = RbpResultPreview.Parse(null);
        appliedResponse = null;
        channelHistories = [];
        isFullRunLoaded = false;
        fullRunRange = null;
        CurrentCursorWindowRange = null;
        windowSession = null;
        WindowText = "尚未到达分析窗口";
        CurrentWindowRangeText = "分析范围不可用";
        RaisePropertyChanged(nameof(LockedWindowText));
        RaisePropertyChanged(nameof(ChannelHistories));
        RaisePropertyChanged(nameof(IsFullRunLoaded));
        RaisePropertyChanged(nameof(FullRunVisibleStartSeconds));
        RaiseChanged();
        ClearTopomap();
    }

    public void Apply(WindowPreviewResponse? response, double cursorSeconds)
    {
        if (response is null)
        {
            ClearWindow();
            return;
        }
        if (IsWindowLocked)
        {
            ApplyLockedResult(response);
            return;
        }
        if (ReferenceEquals(response, appliedResponse) && this.cursorSeconds == cursorSeconds) return;
        this.cursorSeconds = cursorSeconds;

        if (isFullRunLoaded && string.Equals(windowSession, response.RunId, StringComparison.Ordinal))
        {
            appliedResponse = response;
            UpdateCursor(cursorSeconds);
            return;
        }

        if (!string.Equals(windowSession, response.RunId, StringComparison.Ordinal))
        {
            TopomapColorScales.Reset();
            isFullRunLoaded = false;
            fullRunRange = null;
            CurrentCursorWindowRange = null;
            RaisePropertyChanged(nameof(IsFullRunLoaded));
            RaisePropertyChanged(nameof(FullRunVisibleStartSeconds));
        }
        var previous = windowSession == response.RunId && appliedResponse?.RecordingId == response.RecordingId ? preview : null;
        preview = RbpResultPreview.FromReviewWindow(response, previous);
        appliedResponse = response;
        windowSession = response.RunId;
        CurrentWindowRangeText = FormatRange(response.WindowStartSeconds, response.WindowEndSeconds);
        var channelsMatch = channelHistories.Select(history => history.Channel)
            .SequenceEqual(preview.ChannelWindows.Select(point => point.Channel).Distinct(StringComparer.OrdinalIgnoreCase),
                StringComparer.OrdinalIgnoreCase);
        var hasPreviousWindows = channelHistories.Any(history => history.Windows.Count > 0);
        if (preview.ChannelWindows.Count > 0 && (!channelsMatch || previous is null && hasPreviousWindows))
        {
            channelHistories = RbpHistoryProjection.FromVisited(preview.ChannelWindows);
            RaisePropertyChanged(nameof(ChannelHistories));
        }
        else if (preview.ChannelWindows.Count > 0 && response.Status == "available")
        {
            var current = preview.ChannelWindows.Where(point =>
                point.Window.StartSeconds == response.WindowStartSeconds &&
                point.Window.EndSeconds == response.WindowEndSeconds);
            RbpHistoryProjection.AppendVisited(channelHistories, current, RbpResultPreview.MaximumVisitedWindows);
        }
        var latest = preview.Windows.LastOrDefault(window => window.EndSeconds <= cursorSeconds + 1e-9);
        CurrentCursorWindowRange = latest is not null ? (latest.StartSeconds, latest.EndSeconds) : null;
        WindowText = latest is null
            ? "尚未到达分析窗口"
            : $"{latest.StartSeconds:0.###}–{latest.EndSeconds:0.###} s · {latest.State}";
        StatusText = response.Status switch
        {
            "available" => "RBP 窗口已更新。",
            "insufficient_data" => "当前 RBP 窗口数据不足。",
            "rejected" => "当前 RBP 窗口被质量规则拒绝。",
            "unavailable" => "当前 RBP 窗口不可用。",
            _ => $"RBP 窗口状态：{response.Status}",
        };
        RaiseChanged();
    }

    // A locked result is one interval aggregate, never a history sampled at the panel's open time.
    private void ApplyLockedResult(WindowPreviewResponse response)
    {
        if (response.Status != "available" || response.Window is null ||
            response.WindowStartSeconds is not double start || response.WindowEndSeconds is not double end ||
            !double.IsFinite(start) || !double.IsFinite(end) ||
            Math.Abs(start - lockedStartSeconds!.Value) > 1e-6 || Math.Abs(end - lockedEndSeconds!.Value) > 1e-6)
        {
            ClearWindow();
            StatusText = response.Status switch
            {
                "available" => "RBP 返回区间与锁定区间不一致。",
                "rejected" => "当前 RBP 窗口被质量规则拒绝。",
                "insufficient_data" => "当前 RBP 窗口数据不足。",
                _ => "当前 RBP 窗口不可用。",
            };
            return;
        }
        var result = RbpResultPreview.FromReviewWindow(response);
        if (!result.ChannelWindows.Any(p => p.Window.Shares.Any(value => value.HasValue)))
        {
            ClearWindow();
            StatusText = "当前 RBP 窗口没有可用通道。";
            return;
        }
        preview = result;
        appliedResponse = response;
        windowSession = response.RunId;
        cursorSeconds = end;
        isLockedRangeExact = true;
        CurrentCursorWindowRange = (start, end);
        CurrentWindowRangeText = FormatRange(start, end);
        WindowText = $"单窗相对频段功率 · {CurrentWindowRangeText}";
        StatusText = "RBP 窗口已更新。";
        channelHistories = RbpHistoryProjection.FromVisited(result.ChannelWindows);
        RaisePropertyChanged(nameof(ChannelHistories));
        RaisePropertyChanged(nameof(LockedWindowText));
        RaiseChanged();
    }

    private void RaiseChanged()
    {
        RaisePropertyChanged(nameof(Bands));
        RaisePropertyChanged(nameof(Trend));
        RaisePropertyChanged(nameof(HasResult));
    }

    private static string FormatRange(double? start, double? end) =>
        start is double from && end is double to && double.IsFinite(from) && double.IsFinite(to) && to >= from
            ? $"{from:0.###}–{to:0.###} s"
            : "分析范围不可用";
}

public sealed record TopomapBandOption(string Id, string Label)
{
    public override string ToString() => Label;
}

public sealed record TopomapPowerTypeOption(string Id, string Label)
{
    public override string ToString() => Label;
}
