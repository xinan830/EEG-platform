namespace BrainPlatform.Desktop.Modules.Review.Controls;

/// <summary>Shared horizontal time-viewport zoom/pan math for review timeline charts (Hypnogram, SpikeNet2).</summary>
internal sealed class ReviewTimeViewportZoom
{
    public bool IsZoomed { get; private set; }
    public double ViewStart { get; private set; }
    public double ViewEnd { get; private set; }

    public (double Start, double End) EffectiveRange(double fullStart, double fullEnd)
    {
        if (fullEnd <= fullStart) return (fullStart, fullStart);
        if (!IsZoomed || ViewEnd <= ViewStart) return (fullStart, fullEnd);
        var start = Math.Clamp(ViewStart, fullStart, fullEnd);
        var end = Math.Clamp(ViewEnd, start, fullEnd);
        return (start, end);
    }

    public void Reset(double fullStart, double fullEnd)
    {
        ViewStart = fullStart;
        ViewEnd = fullEnd;
        IsZoomed = false;
    }

    public bool SetRange(double fullStart, double fullEnd, double start, double end)
    {
        if (fullEnd <= fullStart) { Reset(fullStart, fullEnd); return false; }
        var clampedStart = Math.Clamp(start, fullStart, fullEnd);
        var clampedEnd = Math.Clamp(end, clampedStart, fullEnd);
        if (clampedEnd - clampedStart >= fullEnd - fullStart - 0.05)
        {
            Reset(fullStart, fullEnd);
            return true;
        }
        ViewStart = clampedStart;
        ViewEnd = clampedEnd;
        IsZoomed = true;
        return true;
    }

    public bool ZoomAt(
        double fullStart, double fullEnd, double anchorFraction, double zoomFactor, double minSpanSeconds)
    {
        if (fullEnd <= fullStart) return false;
        var (curStart, curEnd) = EffectiveRange(fullStart, fullEnd);
        var (newStart, newEnd, zoomed) = ComputeZoomedRange(
            fullStart, fullEnd, curStart, curEnd, anchorFraction, zoomFactor, minSpanSeconds);
        ViewStart = newStart;
        ViewEnd = newEnd;
        IsZoomed = zoomed;
        return true;
    }

    public bool PanFrom(
        double fullStart, double fullEnd, double startViewStart, double startViewEnd, double deltaFraction)
    {
        if (!IsZoomed || fullEnd <= fullStart) return false;
        var (newStart, newEnd) = ComputePannedRange(fullStart, fullEnd, startViewStart, startViewEnd, deltaFraction);
        ViewStart = newStart;
        ViewEnd = newEnd;
        return true;
    }

    public static (double Start, double End, bool IsZoomed) ComputeZoomedRange(
        double fullStart,
        double fullEnd,
        double curStart,
        double curEnd,
        double anchorFraction,
        double zoomFactor,
        double minSpanSeconds)
    {
        var fullSpan = Math.Max(0.0, fullEnd - fullStart);
        if (fullSpan <= 0.0) return (fullStart, fullStart, false);
        var curSpan = Math.Max(1e-6, curEnd - curStart);
        var minSpan = Math.Min(Math.Max(1e-3, minSpanSeconds), fullSpan);
        var newSpan = Math.Clamp(curSpan * zoomFactor, minSpan, fullSpan);
        if (newSpan >= fullSpan - 0.05)
            return (fullStart, fullEnd, false);

        var frac = Math.Clamp(anchorFraction, 0.0, 1.0);
        var anchor = curStart + frac * curSpan;
        var newStart = Math.Clamp(anchor - frac * newSpan, fullStart, fullEnd - newSpan);
        return (newStart, newStart + newSpan, true);
    }

    public static (double Start, double End) ComputePannedRange(
        double fullStart,
        double fullEnd,
        double startViewStart,
        double startViewEnd,
        double deltaFraction)
    {
        var span = Math.Max(0.0, startViewEnd - startViewStart);
        var maxStart = Math.Max(fullStart, fullEnd - span);
        var newStart = Math.Clamp(startViewStart - deltaFraction * span, fullStart, maxStart);
        return (newStart, newStart + span);
    }
}
