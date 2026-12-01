using System.Globalization;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;
using BrainPlatform.Desktop.Modules.Algorithms.Api;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record ReviewScalarPoint(double TimeSeconds, double StartSeconds, double EndSeconds,
    double? Value, string State, string Quality, string Failure,
    System.Text.Json.JsonElement? Evidence, System.Text.Json.JsonElement? Provenance,
    string? EstimateSource = null, double? PeakHz = null, double? CogHz = null, bool SplitPeak = false);

/// <summary>Review-only chart projection; all values and validation come from the algorithm module.</summary>
public sealed class ReviewScalarAnalysisViewModel(string unit,
    Func<DynamicWindowResponse, string?, string?, IReadOnlyList<ReviewScalarPoint>> project,
    string algorithmId = "") : ObservableObject, IDisposable
{
    private IReadOnlyList<ReviewScalarPoint> points = [];
    private string statusText = "尚未准备。";
    private string currentWindowRangeText = "分析范围不可用";
    private string latestValueText = "--";
    private string detailText = "";
    private string iapfDisplayMode = ScalarTrendChartStyle.IapfDisplayModeCog;
    private bool isFullRunLoaded;
    private string? fullRunId;
    private TimeRange? fullRunRange;
    private double cursorSeconds;
    private IAlgorithmClient? fitClient;
    private AnalysisRunResponse? fitRun;
    public IapfFitViewModel Fit { get; } = new();
    public void ConfigureFitClient(IAlgorithmClient? client) => fitClient = client;

    public IReadOnlyList<ReviewScalarPoint> Points { get => points; private set => SetProperty(ref points, value); }
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string CurrentWindowRangeText { get => currentWindowRangeText; private set => SetProperty(ref currentWindowRangeText, value); }
    public string LatestValueText { get => latestValueText; private set => SetProperty(ref latestValueText, value); }
    public string DetailText { get => detailText; private set => SetProperty(ref detailText, value); }
    public string Unit { get; } = unit;
    public bool IsIapf => string.Equals(algorithmId, "iapf", StringComparison.OrdinalIgnoreCase);
    public bool IsFullRunLoaded => isFullRunLoaded;
    public double FullRunStartSeconds => fullRunRange?.StartSeconds ?? 0d;
    public double FullRunEndSeconds => fullRunRange?.EndSeconds ??
        Math.Max(FullRunStartSeconds + 1d, Points.LastOrDefault()?.EndSeconds ?? 1d);

    public void SetStatus(string value) => StatusText = value;

    public string IapfDisplayMode
    {
        get => iapfDisplayMode;
        set
        {
            var normalized = ScalarTrendChartStyle.NormalizeIapfDisplayMode(value);
            if (!SetProperty(ref iapfDisplayMode, normalized))
                return;
            RaisePropertyChanged(nameof(IsIapfCogMode));
            RaisePropertyChanged(nameof(IsIapfCompareMode));
            RaisePropertyChanged(nameof(IsIapfPeakMode));
            RefreshSummary();
        }
    }

    public bool IsIapfCogMode => IsIapf && iapfDisplayMode == ScalarTrendChartStyle.IapfDisplayModeCog;
    public bool IsIapfCompareMode => IsIapf && iapfDisplayMode == ScalarTrendChartStyle.IapfDisplayModeCompare;
    public bool IsIapfPeakMode => IsIapf && iapfDisplayMode == ScalarTrendChartStyle.IapfDisplayModePeak;

    public void ApplyFullRun(AnalysisRunResponse run, double cursorSeconds)
    {
        ArgumentNullException.ThrowIfNull(run);
        var projected = ReviewScalarProjectors.FromFullRun(algorithmId, run);
        fitRun = run;
        fullRunId = run.RunId;
        isFullRunLoaded = true;
        fullRunRange = run.ActualRange ?? run.RequestedRange ??
            (projected.Count > 0 ? new TimeRange(projected[0].StartSeconds, projected[^1].EndSeconds) : null);
        Points = projected;
        RaiseFullRunPropertiesChanged();
        UpdateCursor(cursorSeconds);
    }

    public void UpdateCursor(double cursorSeconds)
    {
        this.cursorSeconds = cursorSeconds;
        if (!isFullRunLoaded) return;

        var active = Points.LastOrDefault(point => point.EndSeconds <= cursorSeconds + 1e-9);
        if (IsIapf && fitClient is not null && fitRun is not null)
        {
            var channel = fitRun.ResultSummary is { } summary &&
                summary.TryGetProperty("metric", out var metric) &&
                metric.TryGetProperty("channel", out var channelProp)
                ? channelProp.GetString() ?? ""
                : "";
            var requestCursor = active?.EndSeconds ?? cursorSeconds;
            _ = Fit.LoadAsync(fitClient, fitRun, requestCursor, channel, active?.EndSeconds);
        }
        var fullText = fullRunRange is { } range && double.IsFinite(range.StartSeconds) && double.IsFinite(range.EndSeconds)
            ? $"全段 {range.StartSeconds:0.###}–{range.EndSeconds:0.###} s"
            : "全段结果";
        CurrentWindowRangeText = active is not null
            ? $"{fullText} · 当前窗 {active.StartSeconds:0.###}–{active.EndSeconds:0.###} s"
            : Points.Count > 0
                ? $"{fullText} · 尚未到达首窗"
                : fullText;
        RefreshSummary();
        if (Points.Count == 0)
            StatusText = "当前录音区间没有可计算的动态窗口。";
        else if (active is not null && active.State is not ("Complete" or "Partial") && !string.IsNullOrWhiteSpace(active.Failure))
            StatusText = active.Failure;
        else
            StatusText = "";
    }

    public void Apply(WindowPreviewResponse? response, string? primaryChannel, string? secondaryChannel)
    {
        if (response is null)
        {
            ClearFullRunState();
            Points = [];
            StatusText = "尚未准备。";
            CurrentWindowRangeText = "分析范围不可用";
            LatestValueText = "--";
            DetailText = "";
            return;
        }
        if (isFullRunLoaded && string.Equals(fullRunId, response.RunId, StringComparison.Ordinal))
        {
            UpdateCursor(response.CursorSeconds);
            return;
        }

        ClearFullRunState();
        if (IsIapf) Fit.ApplyWindow(response.DynamicResponse, primaryChannel ?? "");
        var startSeconds = response.WindowStartSeconds ?? response.DynamicResponse?.Range?.StartSeconds;
        var endSeconds = response.WindowEndSeconds ?? response.DynamicResponse?.Range?.EndSeconds;
        CurrentWindowRangeText = startSeconds is double start && endSeconds is double end &&
            double.IsFinite(start) && double.IsFinite(end) && end >= start
                ? $"{start:0.###}–{end:0.###} s" : "分析范围不可用";

        if (response.DynamicResponse is not { } raw)
        {
            Points = [];
            StatusText = "缺少可验证的算法结果。";
            LatestValueText = "--";
            DetailText = "";
            return;
        }

        try
        {
            var incoming = project(raw, primaryChannel, secondaryChannel);
            Points = points.Where(existing => incoming.All(point => point.TimeSeconds != existing.TimeSeconds))
                .Concat(incoming).OrderBy(point => point.TimeSeconds).TakeLast(256).ToArray();
            RefreshSummary();
            var currentFailure = incoming.LastOrDefault()?.Failure;
            StatusText = response.Status == "available" ? "" :
                !string.IsNullOrWhiteSpace(currentFailure) ? currentFailure :
                response.ReasonCodes.Count == 0 ? $"窗口状态：{response.Status}" : string.Join("、", response.ReasonCodes);
        }
        catch (InvalidOperationException exception)
        {
            Points = [];
            StatusText = $"结果无法展示：{exception.Message}";
            LatestValueText = "--";
            DetailText = "";
        }
    }

    private void ClearFullRunState()
    {
        Fit.Clear();
        fitRun = null;
        if (!isFullRunLoaded && fullRunId is null && fullRunRange is null) return;
        isFullRunLoaded = false;
        fullRunId = null;
        fullRunRange = null;
        RaiseFullRunPropertiesChanged();
    }

    private void RaiseFullRunPropertiesChanged()
    {
        RaisePropertyChanged(nameof(IsFullRunLoaded));
        RaisePropertyChanged(nameof(FullRunStartSeconds));
        RaisePropertyChanged(nameof(FullRunEndSeconds));
    }

    private void RefreshSummary()
    {
        var activeScope = isFullRunLoaded
            ? Points.Where(point => point.EndSeconds <= cursorSeconds + 1e-9)
            : Points;
        var latestValid = activeScope.LastOrDefault(point =>
            point.State is "Complete" or "Partial" &&
            ((point.Value is { } v && double.IsFinite(v)) || (point.CogHz is { } c && double.IsFinite(c))));
        if (IsIapf)
        {
            LatestValueText = latestValid?.Value is { } adopted && double.IsFinite(adopted)
                ? FormatValue(adopted)
                : "--";
            var latestPoint = activeScope.LastOrDefault();
            DetailText = latestPoint?.EstimateSource switch
            {
                "peak" => latestPoint.CogHz is { } cog && double.IsFinite(cog)
                    ? $"Gaussian 峰值 · 重心 {cog.ToString("0.##", CultureInfo.InvariantCulture)} Hz"
                    : "Gaussian 峰值",
                "cog" => "重心回退 (CoG)",
                _ => "",
            };
            return;
        }
        LatestValueText = latestValid?.Value is { } latestVal ? FormatValue(latestVal) : "--";
        DetailText = "";
    }

    private string FormatValue(double value)
    {
        var formatted = value.ToString("0.##", CultureInfo.InvariantCulture);
        var displayUnit = ScalarTrendChartStyle.FormatDisplayUnit(Unit);
        return string.IsNullOrEmpty(displayUnit) ? formatted : $"{formatted} {displayUnit}";
    }

    public void Dispose() => Fit.Dispose();
}
