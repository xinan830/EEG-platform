using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

public sealed record CorticalHaiDiagnostic(string Role, string Exponent, string Offset, string Hai,
    string FitQuality, string CleanRatio, string FitError);

public sealed record CorticalHaiSeriesToggle(string Key, string Label, string Color, bool IsVisible);

/// <summary>One rendering state shared by algorithm details, Review and live cards.</summary>
public sealed class CorticalHaiPresentation : ObservableObject
{
    private static readonly (string Key, string Color)[] SeriesSpecs =
    [
        ("Fz", "#2563EB"), ("Pz", "#16A34A"), ("Oz", "#EA580C"), ("Pz+Oz", "#7C3AED"),
    ];
    private readonly HashSet<string> hiddenRoles = new(StringComparer.Ordinal);
    private IReadOnlyList<CorticalHaiPoint> points = [];
    private double cursor = double.MaxValue;
    private bool isFullRun;
    private string statusText = "等待 30 秒分析窗口";

    public CorticalHaiPresentation()
    {
        ToggleSeriesCommand = new RelayCommand<string>(ToggleSeries);
    }

    public ICommand ToggleSeriesCommand { get; }
    public IReadOnlyList<CorticalHaiPoint> Points => points.Where(point => point.EndSeconds <= cursor + 1e-9).ToArray();
    public IReadOnlyList<CorticalHaiPoint> ChartPoints => isFullRun ? points : Points;
    public double? CursorSeconds => isFullRun && double.IsFinite(cursor) && cursor < double.MaxValue / 2 ? cursor : null;
    public IReadOnlyList<CorticalHaiSeriesToggle> SeriesToggles => SeriesSpecs
        .Select(spec => new CorticalHaiSeriesToggle(spec.Key, spec.Key, spec.Color, !hiddenRoles.Contains(spec.Key))).ToArray();
    public IReadOnlyList<string> VisibleSeries => SeriesSpecs
        .Where(spec => !hiddenRoles.Contains(spec.Key)).Select(spec => spec.Key).ToArray();
    public bool IsFullRun => isFullRun;
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string RoiText => Points.LastOrDefault()?.RoiText ?? "Fz + Pz + Oz / 虚拟 Oz";
    public string CompactRoiText => RoiText.Contains("虚拟 Oz", StringComparison.Ordinal) ? "Fz · Pz · 虚拟 Oz" : "Fz · Pz · Oz";
    public string WindowText => Points.LastOrDefault() is { } point ? $"{point.StartSeconds:0.###}–{point.EndSeconds:0.###} s" : "尚未到达完整窗口";
    public string QualityLabel => StatusText switch
    {
        "clean" => "正常", "partial" => "部分可用", "gate_failed" => "质量未过",
        "unavailable" => "不可用", _ => StatusText,
    };
    public string ShellStatusText => Points.Count > 0 ? string.Empty : StatusText;
    public IReadOnlyList<CorticalHaiDiagnostic> Diagnostics => Points.LastOrDefault() is { } current
        ? new[] { "Fz", "Pz", "Oz", "Pz+Oz" }.Select((role, index) => new CorticalHaiDiagnostic(role,
            Format(current.Exponents[index]), Format(current.Offsets[index]), index < 3 ? Format(current.Hai[index]) : "不适用",
            Format(current.FitQuality[index]), current.CleanRatios?[index]?.ToString("P0") ?? "不可用",
            Format(current.FitErrors?[index]))).ToArray() : [];

    public void Clear(string status = "等待 30 秒分析窗口")
    {
        points = [];
        isFullRun = false;
        cursor = double.MaxValue;
        StatusText = status;
        RaiseValues(chartDataChanged: true);
    }

    public void Apply(CorticalHaiPoint point)
    {
        if (!isFullRun)
            points = points.Where(previous => previous.EndSeconds != point.EndSeconds).Append(point)
                .OrderBy(item => item.EndSeconds).TakeLast(720).ToArray();
        StatusText = point.Quality;
        RaiseValues(chartDataChanged: true);
    }

    public void LoadFull(StructuredPreviewResponse response, double position = double.MaxValue)
    {
        points = CorticalHaiProjection.ReadFull(response);
        isFullRun = true;
        cursor = position;
        StatusText = Points.LastOrDefault()?.Quality ?? "尚未到达完整窗口";
        RaiseValues(chartDataChanged: true);
    }

    public void SetCursor(double value)
    {
        cursor = value;
        StatusText = Points.LastOrDefault()?.Quality ?? "尚未到达完整窗口";
        RaiseValues(chartDataChanged: !isFullRun);
    }

    private void ToggleSeries(string? key)
    {
        if (string.IsNullOrWhiteSpace(key)) return;
        if (!hiddenRoles.Add(key)) hiddenRoles.Remove(key);
        RaisePropertyChanged(nameof(SeriesToggles));
        RaisePropertyChanged(nameof(VisibleSeries));
    }

    private void RaiseValues(bool chartDataChanged = false)
    {
        if (chartDataChanged) RaisePropertyChanged(nameof(ChartPoints));
        RaisePropertyChanged(nameof(CursorSeconds));
        RaisePropertyChanged(nameof(Points));
        RaisePropertyChanged(nameof(RoiText));
        RaisePropertyChanged(nameof(CompactRoiText));
        RaisePropertyChanged(nameof(WindowText));
        RaisePropertyChanged(nameof(QualityLabel));
        RaisePropertyChanged(nameof(ShellStatusText));
        RaisePropertyChanged(nameof(Diagnostics));
    }

    private static string Format(double? value) => value?.ToString("0.###") ?? "不可用";
}
