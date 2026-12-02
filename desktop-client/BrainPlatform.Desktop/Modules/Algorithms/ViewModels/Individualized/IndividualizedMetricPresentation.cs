namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;

public sealed record IndividualizedMetricValue(string Name, string Value, string State, string Color);

/// <summary>Shared returned-value rendering state for details, Review and live.</summary>
public sealed class IndividualizedMetricPresentation(string algorithmId) : ObservableObject
{
    private IReadOnlyList<IndividualizedMetricPoint> points = [];
    private double cursor = double.MaxValue;
    private string status = "等待 IAPF 锁定与指标预热";
    public string AlgorithmId { get; } = algorithmId;
    public string Title => IndividualizedMetricProjection.Title(AlgorithmId);
    public bool IsScore => AlgorithmId == "meditation_feedback";
    public bool IsFullRun { get; private set; }
    public IReadOnlyList<IndividualizedMetricPoint> Points => points.Where(point => point.EndSeconds <= cursor + 1e-9).ToArray();
    private IndividualizedMetricPoint? Current => Points.LastOrDefault();
    public string StatusText { get => status; private set => SetProperty(ref status, value); }
    public string RoiText => Current?.RoiText ?? "Fz + Pz + Oz / 虚拟 Oz";
    public string LockText => Current is { IapfLocked: true } point ? $"IAPF 已锁定 {point.IapfHz:0.00} Hz · 状态段 {point.Epoch}"
        : "IAPF 尚未锁定；10 Hz 仅为先验，不发布个体化科学值";
    public string WindowText => Current is { } point ? $"{point.StartSeconds:0.###}–{point.EndSeconds:0.###} s" : "尚无完整窗口";
    public string DiagnosticText => Current is not { IapfLocked: true }
        ? "需要三个合格 30 秒 IAPF 窗口；最早约 40 秒锁定。分析区间不足 40 秒不产生正式个体化数值，锁定后仍需逐指标预热。"
        : Current.DiagnosticText;
    public IReadOnlyList<IndividualizedMetricValue> Values => Current is { } point ?
        point.Values.Select((pair, index) => new IndividualizedMetricValue(IndividualizedMetricProjection.Label(pair.Key),
            pair.Value?.ToString("0.###") ?? "不可用", StateLabel(point.States[pair.Key]),
            new[] { "SteelBlue", "SeaGreen", "DarkOrange", "MediumPurple" }[index])).ToArray() : [];

    public void Clear(string text = "等待 IAPF 锁定与指标预热")
    {
        points = [];
        IsFullRun = false;
        cursor = double.MaxValue;
        StatusText = text;
        RaiseValues();
    }

    public void Apply(IndividualizedMetricPoint point)
    {
        if (IsFullRun) return;
        points = points.Where(previous => previous.EndSeconds < point.EndSeconds).Append(point).TakeLast(720).ToArray();
        StatusText = point.Quality;
        RaiseValues();
    }

    public void LoadFull(StructuredPreviewResponse response, double position = double.MaxValue)
    {
        points = IndividualizedMetricProjection.ReadFull(AlgorithmId, response);
        IsFullRun = true;
        SetCursor(position);
    }

    public void SetCursor(double seconds)
    {
        cursor = seconds;
        StatusText = Current?.Quality ?? "尚未到达完整窗口";
        RaiseValues();
    }

    private void RaiseValues()
    {
        foreach (var name in new[] { nameof(Points), nameof(Values), nameof(RoiText), nameof(LockText), nameof(WindowText), nameof(DiagnosticText) })
            RaisePropertyChanged(name);
    }

    private static string StateLabel(string state) => state switch
    {
        "ready" => "就绪", "warmup" => "预热中", "iapf_provisional" => "等待 IAPF 锁定",
        "amplitude_threshold" => "幅度超限", "non_finite" => "数据缺失", _ => "当前不可用",
    };
}
