using System.Collections.ObjectModel;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record MicrostateOption<T>(T Id, string Label);

public sealed record MicrostateClassCardItem(
    MicrostateClassSummary Summary,
    double MaxAbsUv,
    string HeaderTitle,
    string VarianceText,
    string OccurrenceText,
    string MeanDurationText,
    string CoverageText);

public sealed record MicrostateGlobalMetricRow(string Name, string Value);

/// <summary>Presentation state and CSV export builder for the EEG Microstates panel.</summary>
public sealed class MicrostatesReviewAnalysisViewModel : ObservableObject
{
    private int selectedClusterCount = 4;
    private string selectedBandpass = "2-20";
    private double selectedWindowSeconds = 60.0;
    private double selectedMinSegmentMs = 20.0;
    private double viewportDurationMs = 2000.0;
    private double viewportOffsetMs;
    private bool showSelfTransitions;
    private bool isLoading;
    private string statusText = "点击「运行聚类」或打开面板后自动提取静息态脑电微状态。";
    private string metadataSummaryText = "等待计算微状态…";
    private string colorScaleMaxText = "+3.0 µV";
    private string colorScaleMinText = "-3.0 µV";
    private double maxAbsUv = 3.0;
    private double totalDurationMs = 60000.0;
    private double gfpStepMs = 4.0;
    private double? cursorRelativeMs;
    private MicrostatesAnalyzeResponse? latestResponse;
    private IReadOnlyList<MicrostateSegmentRun> segments = [];
    private IReadOnlyList<double> gfpUv = [];
    private IReadOnlyList<IReadOnlyList<double>> activeTransitionMatrix = [];
    private IReadOnlyList<IReadOnlyList<double>> expectedTransitionMatrix = [];
    private IReadOnlyList<MicrostateClassSummary> classSummaries = [];

    public IReadOnlyList<MicrostateOption<int>> ClusterCountOptions { get; } =
    [
        new(4, "K = 4 (MS1–MS4)"),
        new(5, "K = 5 (MS1–MS5)"),
        new(6, "K = 6 (MS1–MS6)"),
        new(7, "K = 7 (MS1–MS7)"),
    ];

    public IReadOnlyList<MicrostateOption<string>> BandpassOptions { get; } =
    [
        new("2-20", "2–20 Hz (常用)"),
        new("1-40", "1–40 Hz (宽带)"),
    ];

    public IReadOnlyList<MicrostateOption<double>> WindowDurationOptions { get; } =
    [
        new(30.0, "30 秒"),
        new(60.0, "60 秒"),
        new(120.0, "120 秒"),
        new(300.0, "300 秒"),
        new(600.0, "600 秒"),
    ];

    public IReadOnlyList<MicrostateOption<double>> ViewportDurationOptions { get; } =
    [
        new(1000.0, "1 s"),
        new(2000.0, "2 s"),
        new(5000.0, "5 s"),
        new(10000.0, "10 s"),
    ];

    public ObservableCollection<MicrostateClassCardItem> Classes { get; } = [];
    public ObservableCollection<MicrostateGlobalMetricRow> GlobalMetrics { get; } = [];
    public ObservableCollection<string> Warnings { get; } = [];

    public int SelectedClusterCount
    {
        get => selectedClusterCount;
        set => SetProperty(ref selectedClusterCount, value);
    }

    public string SelectedBandpass
    {
        get => selectedBandpass;
        set => SetProperty(ref selectedBandpass, value);
    }

    public double SelectedWindowSeconds
    {
        get => selectedWindowSeconds;
        set => SetProperty(ref selectedWindowSeconds, value);
    }

    public double SelectedMinSegmentMs
    {
        get => selectedMinSegmentMs;
        set => SetProperty(ref selectedMinSegmentMs, value);
    }

    public double ViewportDurationMs
    {
        get => viewportDurationMs;
        set
        {
            if (SetProperty(ref viewportDurationMs, value))
                ViewportOffsetMs = Math.Clamp(ViewportOffsetMs, 0.0, Math.Max(0.0, TotalDurationMs - value));
        }
    }

    public double ViewportOffsetMs
    {
        get => viewportOffsetMs;
        set => SetProperty(ref viewportOffsetMs, Math.Clamp(value, 0.0, Math.Max(0.0, TotalDurationMs - ViewportDurationMs)));
    }

    public bool ShowSelfTransitions
    {
        get => showSelfTransitions;
        set
        {
            if (SetProperty(ref showSelfTransitions, value))
                UpdateActiveMatrix();
        }
    }

    public bool IsLoading
    {
        get => isLoading;
        private set => SetProperty(ref isLoading, value);
    }

    public string StatusText
    {
        get => statusText;
        private set => SetProperty(ref statusText, value);
    }

    public bool HasData => latestResponse is not null && Classes.Count > 0;
    public bool HasWarnings => Warnings.Count > 0;
    public string WarningsText => string.Join("  |  ", Warnings);

    public string MetadataSummaryText
    {
        get => metadataSummaryText;
        private set => SetProperty(ref metadataSummaryText, value);
    }

    public string ColorScaleMaxText
    {
        get => colorScaleMaxText;
        private set => SetProperty(ref colorScaleMaxText, value);
    }

    public string ColorScaleMinText
    {
        get => colorScaleMinText;
        private set => SetProperty(ref colorScaleMinText, value);
    }

    public double MaxAbsUv
    {
        get => maxAbsUv;
        private set => SetProperty(ref maxAbsUv, value);
    }

    public double TotalDurationMs
    {
        get => totalDurationMs;
        private set => SetProperty(ref totalDurationMs, value);
    }

    public double GfpStepMs
    {
        get => gfpStepMs;
        private set => SetProperty(ref gfpStepMs, value);
    }

    public double? CursorRelativeMs
    {
        get => cursorRelativeMs;
        private set => SetProperty(ref cursorRelativeMs, value);
    }

    public IReadOnlyList<MicrostateSegmentRun> Segments
    {
        get => segments;
        private set => SetProperty(ref segments, value);
    }

    public IReadOnlyList<double> GfpUv
    {
        get => gfpUv;
        private set => SetProperty(ref gfpUv, value);
    }

    public IReadOnlyList<MicrostateClassSummary> ClassSummaries
    {
        get => classSummaries;
        private set => SetProperty(ref classSummaries, value);
    }

    public IReadOnlyList<IReadOnlyList<double>> ActiveTransitionMatrix
    {
        get => activeTransitionMatrix;
        private set => SetProperty(ref activeTransitionMatrix, value);
    }

    public IReadOnlyList<IReadOnlyList<double>> ExpectedTransitionMatrix
    {
        get => expectedTransitionMatrix;
        private set => SetProperty(ref expectedTransitionMatrix, value);
    }

    public IReadOnlyList<IReadOnlyList<double>> DirectedNetworkMatrix =>
        latestResponse?.TransitionMatrix ?? [];

    public string MatrixModeLabel => ShowSelfTransitions ? "含自转移概率" : "条件切换概率（忽略自转移）";

    public double? ActualStartSeconds => latestResponse?.ActualStartSeconds;

    private bool isStale;
    public bool CanExport => HasData && !isStale;
    public void MarkStale(string message) { isStale = true; StatusText = message; RaiseSummaryFlags(); }
    public void SetLoadingStatus(string message) { IsLoading = !string.IsNullOrEmpty(message); StatusText = message; }
    public void Clear(string reason)
    {
        isStale = false;
        latestResponse = null;
        IsLoading = false;
        StatusText = reason;
        MetadataSummaryText = reason;
        Classes.Clear();
        GlobalMetrics.Clear();
        Warnings.Clear();
        ClassSummaries = [];
        Segments = [];
        GfpUv = [];
        ActiveTransitionMatrix = [];
        ExpectedTransitionMatrix = [];
        CursorRelativeMs = null;
        RaiseSummaryFlags();
    }

    public void ApplyResponse(MicrostatesAnalyzeResponse response, double playbackPositionSeconds)
    {
        isStale = false;
        latestResponse = response;
        IsLoading = false;
        StatusText = string.Empty;

        MaxAbsUv = response.MaxAbsUv > 1e-6 ? response.MaxAbsUv : 1.0;
        ColorScaleMaxText = $"+{MaxAbsUv:F1} µV";
        ColorScaleMinText = $"-{MaxAbsUv:F1} µV";
        TotalDurationMs = Math.Max(100.0, response.DurationMs);
        GfpStepMs = response.GfpStepMs;
        ViewportOffsetMs = 0.0;

        Classes.Clear();
        foreach (var cls in response.Classes)
        {
            Classes.Add(new MicrostateClassCardItem(
                cls,
                MaxAbsUv,
                $"Microstate {cls.Label} | {cls.Title}",
                $"解释方差 (GEV): {cls.Gev * 100.0:F1}%",
                $"发生率: {cls.OccurrenceHz:F2} Hz",
                $"平均持续: {cls.MeanDurationMs:F1} ms",
                $"时间覆盖: {cls.CoverageRatio * 100.0:F1}%"));
        }
        ClassSummaries = response.Classes;
        Segments = response.Segments;
        GfpUv = response.GfpUv;
        ExpectedTransitionMatrix = response.ExpectedTransitionMatrix;

        GlobalMetrics.Clear();
        GlobalMetrics.Add(new("全局解释方差 (GEV)", $"{response.GlobalGev * 100.0:F1}%"));
        GlobalMetrics.Add(new("平均持续时间 (Mean Duration)", $"{response.GlobalMeanDurationMs:F1} ms"));
        GlobalMetrics.Add(new("平均转换频率 (Transition Freq)", $"{response.TransitionFrequencyHz:F2} Hz"));
        GlobalMetrics.Add(new("转移熵 (Shannon Entropy)", $"{response.ShannonEntropyBits:F2} bits"));
        GlobalMetrics.Add(new("典型转移路径 (Dominant)", response.DominantSequence));

        Warnings.Clear();
        foreach (var w in response.Warnings) Warnings.Add(w);

        MetadataSummaryText =
            $"{response.Channels.Count} 导皮层通道 | {response.EffectiveSampleRateHz:F0} Hz | " +
            $"分析段 {response.ActualStartSeconds:F1}–{response.ActualEndSeconds:F1}s | " +
            $"{response.Bandpass} Hz {ResolveReferenceSummary(response)} | " +
            $"GFP 峰值 {response.UsedGfpPeakCount}/{response.GfpPeakCount}";

        UpdateActiveMatrix();
        SetCursorSeconds(playbackPositionSeconds);
        RaiseSummaryFlags();
    }

    private static string ResolveReferenceSummary(MicrostatesAnalyzeResponse response)
    {
        var rereference = ReadProvenanceText(response, "rereference");
        if (rereference == "algorithm_average_reference_cortical") return "算法 CAR";

        return ReadProvenanceText(response, "reference_mode") switch
        {
            "original_hardware_reference" => "硬件 REF",
            "mean_reference" => "配置平均参考",
            "algorithm_average_reference" => "算法 CAR",
            _ => "参考方式未声明",
        };
    }

    private static string? ReadProvenanceText(MicrostatesAnalyzeResponse response, string key)
    {
        if (response.Provenance is null || !response.Provenance.TryGetValue(key, out var value)) return null;
        return value switch
        {
            string text => text,
            JsonElement { ValueKind: JsonValueKind.String } element => element.GetString(),
            _ => null,
        };
    }

    public void SetCursorSeconds(double positionSeconds)
    {
        if (latestResponse is null)
        {
            CursorRelativeMs = null;
            return;
        }
        var rel = (positionSeconds - latestResponse.ActualStartSeconds) * 1000.0;
        CursorRelativeMs = rel >= 0.0 && rel <= latestResponse.DurationMs ? rel : null;
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is not { } res) return null;
        var sb = new StringBuilder();
        sb.AppendLine($"# algorithm={res.AlgorithmVersion},input_digest={res.Provenance?.GetValueOrDefault("input_digest")}");
        if (res.Provenance is { Count: > 0 }) sb.AppendLine($"# provenance_json={EscapeCsv(System.Text.Json.JsonSerializer.Serialize(res.Provenance))}");
        sb.AppendLine("Section,Item,Metric,Value");
        sb.AppendLine($"Meta,Recording,Id,{EscapeCsv(res.RecordingId)}");
        sb.AppendLine($"Meta,Window,RangeSeconds,{res.ActualStartSeconds:F2}-{res.ActualEndSeconds:F2}");
        sb.AppendLine($"Meta,ChannelCount,Cortical,{res.Channels.Count}");
        sb.AppendLine($"Meta,Bandpass,Hz,{EscapeCsv(res.Bandpass)}");
        sb.AppendLine($"Meta,SampleRate,EffectiveHz,{res.EffectiveSampleRateHz:F1}");

        foreach (var cls in res.Classes)
        {
            sb.AppendLine($"Class,{cls.Label},GEV,{cls.Gev:F6}");
            sb.AppendLine($"Class,{cls.Label},MeanDurationMs,{cls.MeanDurationMs:F3}");
            sb.AppendLine($"Class,{cls.Label},OccurrenceHz,{cls.OccurrenceHz:F4}");
            sb.AppendLine($"Class,{cls.Label},CoverageRatio,{cls.CoverageRatio:F6}");
        }

        sb.AppendLine($"Global,All,GEV,{res.GlobalGev:F6}");
        sb.AppendLine($"Global,All,MeanDurationMs,{res.GlobalMeanDurationMs:F3}");
        sb.AppendLine($"Global,All,TransitionFrequencyHz,{res.TransitionFrequencyHz:F4}");
        sb.AppendLine($"Global,All,ShannonEntropyBits,{res.ShannonEntropyBits:F4}");
        sb.AppendLine($"Global,All,DominantSequence,{EscapeCsv(res.DominantSequence)}");

        sb.AppendLine();
        sb.AppendLine("TransitionMatrix_NoSelf," + string.Join(",", res.Classes.Select(c => c.Label)));
        for (var i = 0; i < res.Classes.Count; i++)
            sb.AppendLine(res.Classes[i].Label + "," + string.Join(",", res.TransitionMatrix[i].Select(v => v.ToString("F6"))));

        sb.AppendLine();
        sb.AppendLine("ExpectedTransitionMatrix," + string.Join(",", res.Classes.Select(c => c.Label)));
        for (var i = 0; i < res.Classes.Count; i++)
            sb.AppendLine(res.Classes[i].Label + "," + string.Join(",", res.ExpectedTransitionMatrix[i].Select(v => v.ToString("F6"))));

        return sb.ToString();
    }

    private void UpdateActiveMatrix()
    {
        ActiveTransitionMatrix = latestResponse is null
            ? []
            : ShowSelfTransitions ? latestResponse.TransitionMatrixWithSelf : latestResponse.TransitionMatrix;
        RaisePropertyChanged(nameof(MatrixModeLabel));
        RaisePropertyChanged(nameof(DirectedNetworkMatrix));
    }

    private void RaiseSummaryFlags() { RaisePropertyChanged(nameof(HasData)); RaisePropertyChanged(nameof(CanExport)); RaisePropertyChanged(nameof(HasWarnings)); RaisePropertyChanged(nameof(WarningsText)); RaisePropertyChanged(nameof(DirectedNetworkMatrix)); RaisePropertyChanged(nameof(MatrixModeLabel)); }

    private static string EscapeCsv(string value) =>
        value.Contains(',') || value.Contains('"')
            ? $"\"{value.Replace("\"", "\"\"")}\""
            : value;
}
