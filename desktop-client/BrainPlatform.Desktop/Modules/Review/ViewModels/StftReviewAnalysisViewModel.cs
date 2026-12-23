using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Stft;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Publishes validated windows or full-run STFT spectrograms for the Review chart.</summary>
public sealed class StftReviewAnalysisViewModel : ObservableObject
{
    private StftPreview? preview;
    private string statusText = "STFT 尚未准备。";
    private string currentWindowRangeText = "分析范围不可用";
    private string? fullRunId;
    private TimeRange? fullRunRange;
    private IReadOnlyList<(double StartSeconds, double EndSeconds, string State)> fullRunWindows = [];

    public StftPreview? Preview { get => preview; private set => SetProperty(ref preview, value); }
    public bool HasResult => Preview is not null;
    public bool IsFullRunLoaded => fullRunId is not null && Preview is not null;
    public (double StartSeconds, double EndSeconds)? CurrentCursorWindowRange { get; private set; }
    public bool RetainHistory => !IsFullRunLoaded;
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string CurrentWindowRangeText { get => currentWindowRangeText; private set => SetProperty(ref currentWindowRangeText, value); }

    public void ApplyFullRun(string runId, StructuredPreviewResponse structured, double cursorSeconds)
    {
        try
        {
            var merged = StftPreview.ParseDynamicFull(structured);
            fullRunId = runId;
            fullRunRange = structured.ActualRange ?? structured.RequestedRange ?? merged.RequestedRange;
            fullRunWindows = ParseWindowBounds(structured.Windows);
            Preview = merged;
            StatusText = "";
            UpdateCursor(cursorSeconds);
        }
        catch (InvalidOperationException exception)
        {
            ClearFullRunState();
            Preview = null;
            CurrentWindowRangeText = "分析范围不可用";
            StatusText = $"STFT 全量结果无法展示：{exception.Message}";
        }
        RaisePropertyChanged(nameof(HasResult));
        RaisePropertyChanged(nameof(IsFullRunLoaded));
        RaisePropertyChanged(nameof(RetainHistory));
    }

    public void UpdateCursor(double cursorSeconds)
    {
        if (fullRunRange is null) return;
        var fullText = $"全段 {FormatRange(fullRunRange.StartSeconds, fullRunRange.EndSeconds)}";
        var active = fullRunWindows.LastOrDefault(window => window.EndSeconds <= cursorSeconds + 1e-9);
        CurrentCursorWindowRange = active.EndSeconds > active.StartSeconds ? (active.StartSeconds, active.EndSeconds) : null;
        CurrentWindowRangeText = active.EndSeconds > active.StartSeconds
            ? $"{fullText} · 当前窗 {FormatRange(active.StartSeconds, active.EndSeconds)}"
            : fullText;
    }

    public void Apply(WindowPreviewResponse? response)
    {
        if (response is null)
        {
            ClearFullRunState();
            Preview = null;
            CurrentWindowRangeText = "分析范围不可用";
            StatusText = "STFT 尚未准备。";
            RaisePropertyChanged(nameof(HasResult));
            RaisePropertyChanged(nameof(IsFullRunLoaded));
            RaisePropertyChanged(nameof(RetainHistory));
            return;
        }
        if (IsFullRunLoaded && string.Equals(fullRunId, response.RunId, StringComparison.Ordinal))
        {
            UpdateCursor(response.CursorSeconds);
            return;
        }

        ClearFullRunState();
        StftPreview? nextPreview = null;
        CurrentWindowRangeText = FormatRange(response.WindowStartSeconds, response.WindowEndSeconds);
        StatusText = $"{response.Status} · {string.Join("、", response.ReasonCodes)}";
        if (response.Status == "available")
        {
            try
            {
                nextPreview = StftPreview.FromReviewWindow(response);
                StatusText = "";
            }
            catch (InvalidOperationException exception)
            {
                StatusText = $"STFT 结果无法展示：{exception.Message}";
            }
        }
        Preview = nextPreview;
        RaisePropertyChanged(nameof(HasResult));
        RaisePropertyChanged(nameof(IsFullRunLoaded));
        RaisePropertyChanged(nameof(RetainHistory));
    }

    private void ClearFullRunState()
    {
        fullRunId = null;
        fullRunRange = null;
        fullRunWindows = [];
        CurrentCursorWindowRange = null;
    }

    private static IReadOnlyList<(double StartSeconds, double EndSeconds, string State)> ParseWindowBounds(
        IReadOnlyList<JsonElement> windows)
    {
        var list = new List<(double, double, string)>(windows.Count);
        foreach (var window in windows)
        {
            if (window.ValueKind != JsonValueKind.Object ||
                !window.TryGetProperty("start_s", out var startEl) || !startEl.TryGetDouble(out var start) ||
                !window.TryGetProperty("end_s", out var endEl) || !endEl.TryGetDouble(out var end))
                continue;
            var state = window.TryGetProperty("state", out var stateEl) && stateEl.ValueKind == JsonValueKind.String
                ? stateEl.GetString() ?? ""
                : "";
            if (double.IsFinite(start) && double.IsFinite(end) && end > start)
                list.Add((start, end, state));
        }
        list.Sort((a, b) => a.Item2.CompareTo(b.Item2));
        return list;
    }

    private static string FormatRange(double? start, double? end) =>
        start is double from && end is double to && double.IsFinite(from) && double.IsFinite(to) && from >= 0 && to > from
            ? $"{from:0.###}–{to:0.###} s"
            : "分析范围不可用";
}
