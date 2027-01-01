using BrainPlatform.Desktop.Shared.Time;

namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

/// <summary>Recording-absolute half-open sample windows for navigation and link commits.</summary>
internal static class ReviewWindowResolver
{
    internal static ReviewLinkedWindow FromEvent(long start, long length, double span, double duration, int rate)
    {
        if (rate <= 0 || !double.IsFinite(duration) || duration <= 0 ||
            start < 0 || start >= Math.Round(duration * rate) || length < 0 ||
            length > Math.Round(duration * rate) - start)
            throw new ArgumentException("事件超出录音范围。");
        if (length == 0)
        {
            if (!double.IsFinite(span) || span <= 0 || span > duration || Math.Round(span * rate) < 1)
                throw new ArgumentException("请先填写有效的分析时长。");
            length = (long)Math.Round(span * rate);
            start = Math.Clamp(start - length / 2, 0, (long)Math.Round(duration * rate) - length);
        }
        return new(start / (double)rate, (start + length) / (double)rate,
            start, start + length, rate, "选中事件");
    }

    internal static ReviewLinkedWindow FromCursor(double cursor, double span, double duration, double rate)
    {
        var window = new ReviewLinkedWindow(0, span, null, null, rate, "游标对齐窗");
        return MoveToCursor(window, cursor, duration) with { OriginDescription = window.OriginDescription };
    }

    // Move the window end to the cursor in samples. The interval length is
    // preserved and the whole window is translated at recording boundaries.
    internal static ReviewLinkedWindow MoveToCursor(ReviewLinkedWindow window, double cursor, double recordingDuration)
    {
        var current = Align(window);
        var rate = window.SamplingRateHz;
        if (current.StartSample is not long first || current.EndSample is not long stop ||
            stop <= first || !double.IsFinite(cursor)) return window;
        var count = stop - first;
        var total = (long)Math.Round(recordingDuration * rate);
        if (count > total) return window;
        var cursorSample = RecordingTimeMapper.FloorSample(Math.Clamp(cursor, 0, recordingDuration), rate);
        var start = Math.Clamp(cursorSample - count, 0L, total - count);
        if (start == first) return current;
        return new(start / rate, (start + count) / rate,
            start, start + count, rate, "游标终点联动窗");
    }

    // Resolve once before digesting or dispatching. Match SampleRange.from_seconds.
    internal static ReviewLinkedWindow Align(ReviewLinkedWindow window)
    {
        var rate = window.SamplingRateHz;
        if (!window.IsValid || !double.IsFinite(rate) || rate <= 0) return window;
        var first = RecordingTimeMapper.FloorSample(window.StartSeconds, rate);
        var stop = checked((long)Math.Round(window.EndSeconds * rate, MidpointRounding.ToEven));
        return window with
        {
            StartSeconds = first / rate, EndSeconds = stop / rate,
            StartSample = first, EndSample = stop
        };
    }

    internal static string? DurationError(string id, double seconds, string? band = null,
        double slidingWindow = 0, double slidingStep = 0)
    {
        if (!double.IsFinite(seconds) || seconds <= 0) return "时间窗不能为空。";
        var epochMinimum = 5 * ReviewLinkCapabilities.ConnectivityEpochSeconds(band);
        var (minimum, maximum, title) = id switch
        {
            "psd" or "rbp" or "stft" => (4d, double.PositiveInfinity, $"{id.ToUpperInvariant()} 频谱分析"),
            "source_localization" => (band switch { "delta" => 10d, "theta" => 5d, _ => 4d },
                60d, $"3D 源定位 {band} 频段"),
            "connectivity" => (epochMinimum, 300d, "静态功能连接当前频段"),
            "dynamic_connectivity" => (Math.Max(epochMinimum, slidingWindow) + Math.Max(1d, slidingStep),
                double.PositiveInfinity, "动态连接（至少两个滑窗）"),
            "envelope_cap" or "gaussian_hmm" => (30d, double.PositiveInfinity, "包络状态分析"),
            "pac" => (10d, 300d, "PAC"),
            "microstates" => (10d, 1800d, "微状态"),
            "entropy" => (20d, 600d, "熵值复杂度地图"),
            "specparam" => (4d, 600d, "Specparam"),
            _ => (0d, double.PositiveInfinity, "分析")
        };
        if (seconds >= minimum - 1e-9 && seconds <= maximum + 1e-9) return null;
        var limit = double.IsFinite(maximum) ? $"要求 {minimum:F0}–{maximum:F0} s" : $"至少需要 {minimum:F0} s";
        return $"{title}{limit}（当前 {seconds:F3} s），请调整窗口。";
    }
}
