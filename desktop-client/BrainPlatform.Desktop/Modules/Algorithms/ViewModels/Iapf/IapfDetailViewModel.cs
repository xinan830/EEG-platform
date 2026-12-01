using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;

public sealed class IapfDetailViewModel : AlgorithmSpecificDetailViewModel, IAlgorithmQualitySource
{
    private IapfResultPreview? preview;
    private bool isFailureDetailsExpanded;
    private string? windowSession;
    public IapfFitViewModel Fit { get; } = new();

    internal IapfDetailViewModel(AlgorithmListViewModel catalog) : base(catalog, "iapf")
    {
        catalog.Disposing += Fit.Dispose;
        catalog.FitInvalidated += () => Fit.Clear();
        RefreshPreview();
    }

    public IapfResultPoint? CurrentPoint => preview?.CurrentAt(Catalog.DynamicPreviewCursorSeconds);

    // Full results are the source of truth, but the chart is a playback
    // projection: only windows whose endpoint has reached the cursor are
    // released. This keeps a completed full run from painting the future.
    public IReadOnlyList<IapfResultPoint> TrendPoints =>
        preview?.VisibleThrough(Catalog.DynamicPreviewCursorSeconds) ?? [];

    public bool IsDynamicResult => preview?.IsDynamic == true;
    public double TimelineStartSeconds => preview?.DynamicPoints.FirstOrDefault()?.StartSeconds ?? 0;
    public double TimelineEndSeconds => preview?.DynamicPoints.LastOrDefault()?.EndSeconds ?? 1;
    public string ValueText => CurrentPoint?.ValueHz is double value ? $"{value:0.##} Hz" : "不可用";
    public string ChannelText => preview?.Channel is { Length: > 0 } channel ? channel : "未提供";
    public string MethodText => CurrentPoint?.Source switch
    {
        "peak" => "峰值",
        "cog" => "频谱重心",
        _ => "未提供",
    };
    public string PeakText => FormatHz(CurrentPoint?.PeakHz);
    public string CogText => FormatHz(CurrentPoint?.CogHz);
    public string FitText => CurrentPoint?.ModelR2 is double value ? value.ToString("0.###") : "未提供";
    public string WindowText => CurrentPoint is { } point && double.IsFinite(point.StartSeconds) && double.IsFinite(point.EndSeconds)
        ? Catalog.TimeDisplay.FormatRange(point.StartSeconds, point.EndSeconds) : "尚未到达分析窗口";
    protected override void OnTimeDisplayChanged() => RaisePropertyChanged(nameof(WindowText));
    public string StatusText => CurrentPoint is not { } point
        ? Catalog.LastRun?.Error?.Message ?? "尚无结果"
        : point.ValueHz is null
            ? point.Failure is { Length: > 0 } failure ? failure
                : point.State == "Partial" ? "尚未形成完整窗口" : "当前窗口不可用"
            : point.Quality == "clean" ? "质量门通过" : point.Quality;
    public string QualityText => Catalog.LastRun?.Error is not null ? "运行失败"
        : CurrentPoint is not { } current ? Catalog.LastRun is null ? "尚未运行分析" : "尚未到达分析窗口"
        : current.State == "Partial" ? "窗口未完整"
        : AlgorithmResultFormatter.FormatQualityStatus(current.Quality);
    private IReadOnlyList<IapfResultPoint> ReleasedPoints => preview?.VisibleThrough(Catalog.DynamicPreviewCursorSeconds) ?? [];
    public int UnavailableWindowCount => ReleasedPoints.Count(point => point.State == "Unavailable");
    public int RejectedWindowCount => ReleasedPoints.Count(point => point.State == "Rejected");
    public string WindowStateSummary => preview is null ? "暂无窗口状态"
        : !preview.IsDynamic ? "静态分析"
        : ReleasedPoints.Count == 0 ? "暂无窗口状态"
        : string.Join("、", ReleasedPoints.GroupBy(point => point.State)
            .Select(group => $"{AlgorithmResultFormatter.FormatWindowStateForDisplay(group.Key)}：{group.Count()}"));
    private IEnumerable<IapfResultPoint> ReleasedFailures => ReleasedPoints.Where(point => point.Failure.Length > 0);
    public string FailureReasonText => Catalog.LastRun?.Error?.Message ?? (preview is not { IsDynamic: true }
        ? CurrentPoint?.Failure is { Length: > 0 } failure ? failure : "暂无失败原因"
        : ReleasedFailures.LastOrDefault() is { } latest
            ? $"已有 {ReleasedFailures.Count()} 个失败窗口；最近原因：{latest.Failure}"
            : "暂无失败原因");
    public string FailureDetailsText => Catalog.LastRun?.Error?.Message ?? (preview is not { IsDynamic: true }
        ? CurrentPoint?.Failure is { Length: > 0 } failure ? failure : "暂无失败窗口。"
        : ReleasedFailures.Any()
            ? string.Join(Environment.NewLine, ReleasedFailures.Select(point =>
                $"{point.StartSeconds:0.###}–{point.EndSeconds:0.###} s：{point.Failure}"))
            : "暂无失败窗口。");
    public bool IsFailureDetailsExpanded
    {
        get => isFailureDetailsExpanded;
        private set => SetProperty(ref isFailureDetailsExpanded, value);
    }
    public ICommand ToggleFailureDetailsCommand => new RelayCommand(() => IsFailureDetailsExpanded = !IsFailureDetailsExpanded);

    protected override void OnCatalogPropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs args)
    {
        base.OnCatalogPropertyChanged(sender, args);
        if (args.PropertyName is nameof(AlgorithmListViewModel.LastRun)
            or nameof(AlgorithmListViewModel.BackgroundFullRun)
            or nameof(AlgorithmListViewModel.SelectedAlgorithm))
            RefreshPreview();
        else if (args.PropertyName == nameof(AlgorithmListViewModel.DisplayedAnalysisWindow))
        {
            if (IsServingCompletedBackgroundFullRun)
            {
                // The completed full series is already authoritative. A
                // cursor move must only change CurrentPoint, not replace the
                // series with the windows visited during dragging.
                RaiseResultProperties();
                return;
            }
            if (Algorithm?.Id == "iapf" && Catalog.DisplayedAnalysisWindow is { } response)
            {
                preview = IapfResultPreview.FromWindow(response, Catalog.SelectedChannel ?? "",
                    windowSession == response.SessionId ? preview : null);
                windowSession = response.SessionId;
            }
            else { windowSession = null; preview = null; }
            RaisePropertyChanged(nameof(IsDynamicResult));
            RaisePropertyChanged(nameof(TimelineStartSeconds)); RaisePropertyChanged(nameof(TimelineEndSeconds));
            RaisePropertyChanged(nameof(ChannelText)); RaiseResultProperties();
        }
        else if (args.PropertyName is nameof(AlgorithmListViewModel.DynamicPreviewCursorSeconds))
            RaiseResultProperties();
    }

    private void RefreshPreview()
    {
        windowSession = null;
        preview = Algorithm?.Id == "iapf"
            ? CompletedBackgroundFullRun?.ResultSummary is { } fullSummary
                ? IapfResultPreview.Parse(fullSummary)
                : Catalog.DisplayedAnalysisWindow is { } response
                ? IapfResultPreview.FromWindow(response, Catalog.SelectedChannel ?? "")
                : IapfResultPreview.Parse(Catalog.LastRun?.ResultSummary)
            : null;
        if (!IsServingCompletedBackgroundFullRun && Algorithm?.Id == "iapf" && Catalog.DisplayedAnalysisWindow is { } displayed)
            windowSession = displayed.SessionId;
        IsFailureDetailsExpanded = false;
        RaisePropertyChanged(nameof(IsDynamicResult));
        RaisePropertyChanged(nameof(TimelineStartSeconds));
        RaisePropertyChanged(nameof(TimelineEndSeconds));
        RaisePropertyChanged(nameof(ChannelText));
        RaiseResultProperties();
    }

    private void RaiseResultProperties()
    {
        var run = CompletedBackgroundFullRun ?? Catalog.LastRun;
        if (Algorithm?.Id == "iapf" && run is { Status: "completed", ResultSummary: not null } &&
            Catalog.IsCurrentFitRun(run))
            _ = Fit.LoadAsync(Catalog.Client, run, IsDynamicResult ? Catalog.DynamicPreviewCursorSeconds : null,
                ChannelText, CurrentPoint?.EndSeconds);
        else if (Algorithm?.Id == "iapf") Fit.ApplyWindow(Catalog.DisplayedAnalysisWindow, ChannelText);
        else Fit.Clear();
        RaisePropertyChanged(nameof(CurrentPoint));
        RaisePropertyChanged(nameof(TrendPoints));
        RaisePropertyChanged(nameof(ValueText));
        RaisePropertyChanged(nameof(MethodText));
        RaisePropertyChanged(nameof(PeakText));
        RaisePropertyChanged(nameof(CogText));
        RaisePropertyChanged(nameof(FitText));
        RaisePropertyChanged(nameof(WindowText));
        RaisePropertyChanged(nameof(StatusText));
        RaisePropertyChanged(nameof(QualityText));
        RaisePropertyChanged(nameof(UnavailableWindowCount));
        RaisePropertyChanged(nameof(RejectedWindowCount));
        RaisePropertyChanged(nameof(WindowStateSummary));
        RaisePropertyChanged(nameof(FailureReasonText));
        RaisePropertyChanged(nameof(FailureDetailsText));
    }

    private static string FormatHz(double? value) => value is double number ? $"{number:0.##} Hz" : "未提供";
}
