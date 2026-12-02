namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

public sealed record CorticalHaiDiagnostic(string Role, string Exponent, string Offset, string Hai,
    string FitQuality, string CleanRatio, string FitError);

/// <summary>One rendering state shared by algorithm details, Review and live cards.</summary>
public sealed class CorticalHaiPresentation : ObservableObject
{
    private IReadOnlyList<CorticalHaiPoint> points = [];
    private double cursor = double.MaxValue;
    private bool isFullRun;
    private string statusText = "等待 30 秒分析窗口";

    public IReadOnlyList<CorticalHaiPoint> Points => points.Where(point => point.EndSeconds <= cursor + 1e-9).ToArray();
    public bool IsFullRun => isFullRun;
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string RoiText => Points.LastOrDefault()?.RoiText ?? "Fz + Pz + Oz / 虚拟 Oz";
    public string WindowText => Points.LastOrDefault() is { } point ? $"{point.StartSeconds:0.###}–{point.EndSeconds:0.###} s" : "尚未到达完整窗口";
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
        RaiseValues();
    }

    public void Apply(CorticalHaiPoint point)
    {
        if (!isFullRun)
            points = points.Where(previous => previous.EndSeconds != point.EndSeconds).Append(point)
                .OrderBy(item => item.EndSeconds).TakeLast(720).ToArray();
        StatusText = point.Quality;
        RaiseValues();
    }

    public void LoadFull(StructuredPreviewResponse response, double position = double.MaxValue)
    {
        points = CorticalHaiProjection.ReadFull(response);
        isFullRun = true;
        SetCursor(position);
    }

    public void SetCursor(double value)
    {
        cursor = value;
        StatusText = Points.LastOrDefault()?.Quality ?? "尚未到达完整窗口";
        RaiseValues();
    }

    private void RaiseValues()
    {
        RaisePropertyChanged(nameof(Points));
        RaisePropertyChanged(nameof(RoiText));
        RaisePropertyChanged(nameof(WindowText));
        RaisePropertyChanged(nameof(Diagnostics));
    }

    private static string Format(double? value) => value?.ToString("0.###") ?? "不可用";
}
