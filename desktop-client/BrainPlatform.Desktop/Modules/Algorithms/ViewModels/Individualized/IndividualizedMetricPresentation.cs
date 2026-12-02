using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;

public sealed record IndividualizedMetricValue(string Key, string Name, string Value, string State, string Color, bool IsVisible = true);

/// <summary>Shared returned-value rendering state for details, Review and live.</summary>
public sealed class IndividualizedMetricPresentation : ObservableObject
{
    private readonly HashSet<string> hiddenFields = new(StringComparer.Ordinal);
    private IReadOnlyList<IndividualizedMetricPoint> points = [];
    private double cursor = double.MaxValue;
    private string status = "等待 IAPF 锁定与指标预热";

    public IndividualizedMetricPresentation(string algorithmId)
    {
        AlgorithmId = algorithmId;
        ToggleSeriesCommand = new RelayCommand<string>(ToggleSeries);
    }

    public string AlgorithmId { get; }
    public ICommand ToggleSeriesCommand { get; }
    public string Title => IndividualizedMetricProjection.Title(AlgorithmId);
    public bool IsScore => AlgorithmId == "meditation_feedback";
    public bool IsFullRun { get; private set; }
    public IReadOnlyList<IndividualizedMetricPoint> Points => points.Where(point => point.EndSeconds <= cursor + 1e-9).ToArray();
    public IReadOnlyList<IndividualizedMetricPoint> ChartPoints => IsFullRun ? points : Points;
    public double? CursorSeconds => IsFullRun && double.IsFinite(cursor) && cursor < double.MaxValue / 2 ? cursor : null;
    public IReadOnlyList<string> VisibleSeries => IndividualizedMetricProjection.Fields.TryGetValue(AlgorithmId, out var fields)
        ? fields.Where(key => !hiddenFields.Contains(key)).ToArray() : [];
    private IndividualizedMetricPoint? Current => Points.LastOrDefault();
    public string StatusText { get => status; private set => SetProperty(ref status, value); }
    public string RoiText => Current?.RoiText ?? "Fz + Pz + Oz / 虚拟 Oz";
    public string CompactRoiText => RoiText.Contains("虚拟 Oz", StringComparison.Ordinal) ? "Fz · Pz · 虚拟 Oz" : "Fz · Pz · Oz";
    public bool IsIapfLocked => Current?.IapfLocked == true;
    public string CompactLockText => Current is { IapfLocked: true } point ? $"IAPF {point.IapfHz:0.00} Hz" : "等待 IAPF 锁定";
    public string LockText => Current is { IapfLocked: true } point ? $"IAPF 已锁定 {point.IapfHz:0.00} Hz · 状态段 {point.Epoch}"
        : "IAPF 尚未锁定；10 Hz 仅为先验，不发布个体化科学值";
    public string WindowText => Current is { } point ? $"{point.StartSeconds:0.###}–{point.EndSeconds:0.###} s" : "尚无完整窗口";
    public string DiagnosticText => Current is not { IapfLocked: true }
        ? "需要三个合格 30 秒 IAPF 窗口；最早约 40 秒锁定。分析区间不足 40 秒不产生正式个体化数值，锁定后仍需逐指标预热。"
        : Current.DiagnosticText;
    public string CompactDiagnosticText => Current is not { IapfLocked: true }
        ? "需累计 3 个合格 30 s IAPF 窗口（最早约 40 s 锁定）"
        : string.IsNullOrWhiteSpace(Current.DiagnosticText) || Current.DiagnosticText == "各曲线独立预热与质量状态"
            ? string.Empty : Current.DiagnosticText;
    public string QualityLabel => FormatQuality(StatusText);
    public string ShellStatusText => Points.Count > 0 ? string.Empty : StatusText;
    public IReadOnlyList<IndividualizedMetricValue> Values => Current is { } point ?
        point.Values.Select((pair, index) => new IndividualizedMetricValue(pair.Key, IndividualizedMetricProjection.Label(pair.Key),
            pair.Value?.ToString("0.###") ?? "不可用", StateLabel(point.States[pair.Key]),
            new[] { "#2563EB", "#16A34A", "#EA580C", "#7C3AED" }[index], !hiddenFields.Contains(pair.Key))).ToArray() : [];

    public void Clear(string text = "等待 IAPF 锁定与指标预热")
    {
        points = [];
        IsFullRun = false;
        cursor = double.MaxValue;
        StatusText = text;
        RaiseValues(chartDataChanged: true);
    }

    public void Apply(IndividualizedMetricPoint point)
    {
        if (IsFullRun) return;
        points = points.Where(previous => previous.EndSeconds < point.EndSeconds).Append(point).TakeLast(720).ToArray();
        StatusText = point.Quality;
        RaiseValues(chartDataChanged: true);
    }

    public void LoadFull(StructuredPreviewResponse response, double position = double.MaxValue)
    {
        points = IndividualizedMetricProjection.ReadFull(AlgorithmId, response);
        IsFullRun = true;
        cursor = position;
        StatusText = Current?.Quality ?? "尚未到达完整窗口";
        RaiseValues(chartDataChanged: true);
    }

    public void SetCursor(double seconds)
    {
        cursor = seconds;
        StatusText = Current?.Quality ?? "尚未到达完整窗口";
        RaiseValues(chartDataChanged: !IsFullRun);
    }

    private void ToggleSeries(string? key)
    {
        if (string.IsNullOrWhiteSpace(key)) return;
        if (!hiddenFields.Add(key)) hiddenFields.Remove(key);
        RaisePropertyChanged(nameof(Values));
        RaisePropertyChanged(nameof(VisibleSeries));
    }

    private void RaiseValues(bool chartDataChanged = false)
    {
        if (chartDataChanged) RaisePropertyChanged(nameof(ChartPoints));
        RaisePropertyChanged(nameof(CursorSeconds));
        foreach (var name in new[] { nameof(Points), nameof(Values), nameof(VisibleSeries), nameof(RoiText), nameof(CompactRoiText), nameof(IsIapfLocked), nameof(CompactLockText), nameof(LockText), nameof(WindowText), nameof(DiagnosticText), nameof(CompactDiagnosticText), nameof(QualityLabel), nameof(ShellStatusText) })
            RaisePropertyChanged(name);
    }

    private static string FormatQuality(string status) => status switch
    {
        "clean" => "正常", "partial" => "部分可用", "insufficient_data" => "预热中",
        "gate_failed" => "质量未过", "unavailable" => "不可用", _ => status,
    };

    private static string StateLabel(string state) => state switch
    {
        "ready" => "就绪", "warmup" => "预热中", "iapf_provisional" => "等待 IAPF 锁定",
        "amplitude_threshold" => "幅度超限", "non_finite" => "数据缺失", _ => "当前不可用",
    };
}
