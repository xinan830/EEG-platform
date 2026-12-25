using BrainPlatform.Desktop.Shared.Time;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

internal static class ReviewIntervalText
{
    // Coverage is the extent of complete segments, not the sum of clean samples.
    internal static string Coverage(double start, double end, double? requestedEnd,
        RecordingTimeDisplayContext? timeDisplay = null)
    {
        string Range(double stop) => timeDisplay?.FormatRange(start, stop)
            ?? $"{start:0.######}–{stop:0.######} s";
        if (requestedEnd is not double requested || requested - end <= 1e-9)
            return Range(end);
        return $"选区 {Range(requested)} · 分段覆盖 {Range(end)} · 末尾 {requested - end:0.######} s 未参与统计";
    }
}
