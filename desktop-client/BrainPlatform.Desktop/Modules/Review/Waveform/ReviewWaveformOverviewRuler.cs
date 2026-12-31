using System.Globalization;
using System.Windows;
using System.Windows.Media;

namespace BrainPlatform.Desktop.Modules.Review.Waveform;

/// <summary>
/// Sticky top time ruler aligned pixel-for-pixel with ReviewWaveformOverviewPlot.
/// Renders adaptive time ticks, the current main-view viewport band, a dark playhead time badge, and hover indicator.
/// </summary>
internal sealed class ReviewWaveformOverviewRuler : FrameworkElement
{
    private static readonly Typeface RulerTypeface = new("Consolas, Segoe UI");
    private static readonly Brush BackgroundBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xF8, 0xFA, 0xFC)));
    private static readonly Brush TickTextBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x47, 0x55, 0x69)));
    private static readonly Pen TickPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0xCB, 0xD5, 0xE1))), 1));
    private static readonly Pen BorderPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0))), 1));
    private static readonly Brush ViewportBrush = Freeze(new SolidColorBrush(Color.FromArgb(0x16, 0x0F, 0x17, 0x2A)));
    private static readonly Brush PlayheadBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x0F, 0x17, 0x2A)));
    private static readonly Brush PlayheadTextBrush = Freeze(new SolidColorBrush(Colors.White));
    private static readonly Brush HoverMarkerBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xDC, 0x26, 0x26)));

    private readonly Func<double, string> formatTime;
    private double viewStartSeconds;
    private double viewEndSeconds;
    private double plotLeft = ReviewWaveformOverviewPlot.DefaultLabelWidth;
    private double plotWidth;
    private double? viewportStartSeconds;
    private double? viewportEndSeconds;
    private double? currentPositionSeconds;
    private double? hoverSeconds;

    public ReviewWaveformOverviewRuler(double windowStartSeconds, double windowEndSeconds, Func<double, string> formatTime)
    {
        viewStartSeconds = windowStartSeconds;
        viewEndSeconds = windowEndSeconds;
        this.formatTime = formatTime;
        Height = 32;
        SnapsToDevicePixels = true;
    }

    public void UpdateViewRange(double startSeconds, double endSeconds)
    {
        if (Math.Abs(viewStartSeconds - startSeconds) < 1e-9 && Math.Abs(viewEndSeconds - endSeconds) < 1e-9) return;
        viewStartSeconds = startSeconds;
        viewEndSeconds = endSeconds;
        InvalidateVisual();
    }

    public void UpdatePlotBounds(double left, double width)
    {
        if (Math.Abs(plotLeft - left) < 0.1 && Math.Abs(plotWidth - width) < 0.1) return;
        plotLeft = left;
        plotWidth = width;
        InvalidateVisual();
    }

    public void UpdateNavigationState(double? viewportStart, double? viewportEnd, double? currentPosition)
    {
        viewportStartSeconds = viewportStart;
        viewportEndSeconds = viewportEnd;
        currentPositionSeconds = currentPosition;
        InvalidateVisual();
    }

    public void SetHoverSeconds(double? seconds)
    {
        if (hoverSeconds == seconds) return;
        hoverSeconds = seconds;
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext context)
    {
        base.OnRender(context);
        context.DrawRectangle(BackgroundBrush, null, new Rect(0, 0, ActualWidth, ActualHeight));
        context.DrawLine(BorderPen, new Point(0, ActualHeight - 0.5), new Point(ActualWidth, ActualHeight - 0.5));

        var duration = viewEndSeconds - viewStartSeconds;
        if (plotWidth <= 20 || duration <= 0) return;

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        if (viewportStartSeconds is { } vs && viewportEndSeconds is { } ve && ve > vs &&
            ve >= viewStartSeconds && vs <= viewEndSeconds)
        {
            var x1 = plotLeft + Math.Clamp((vs - viewStartSeconds) / duration, 0, 1) * plotWidth;
            var x2 = plotLeft + Math.Clamp((ve - viewStartSeconds) / duration, 0, 1) * plotWidth;
            context.DrawRectangle(ViewportBrush, null, new Rect(x1, 0, Math.Max(2, x2 - x1), ActualHeight - 1));
        }

        foreach (var seconds in ComputeNiceTicks(viewStartSeconds, viewEndSeconds))
        {
            var x = plotLeft + (seconds - viewStartSeconds) / duration * plotWidth;
            context.DrawLine(TickPen, new Point(x, ActualHeight - 6), new Point(x, ActualHeight - 1));
            var text = new FormattedText(formatTime(seconds), CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight, RulerTypeface, 10.5, TickTextBrush, dpi);
            var minX = plotLeft + 2;
            var maxX = Math.Max(minX, plotLeft + plotWidth - text.Width - 2);
            context.DrawText(text, new Point(Math.Clamp(x - text.Width / 2, minX, maxX), 11));
        }

        if (currentPositionSeconds is { } pos && pos >= viewStartSeconds && pos <= viewEndSeconds)
        {
            var px = plotLeft + (pos - viewStartSeconds) / duration * plotWidth;
            var labelText = new FormattedText(formatTime(pos), CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight, RulerTypeface, 10, PlayheadTextBrush, dpi);
            var badgeW = labelText.Width + 10;
            var badgeH = labelText.Height + 3;
            var badgeX = Math.Clamp(px - badgeW / 2, plotLeft + 1, Math.Max(plotLeft + 1, plotLeft + plotWidth - badgeW - 1));
            context.DrawRoundedRectangle(PlayheadBrush, null, new Rect(badgeX, 2, badgeW, badgeH), 3.5, 3.5);
            context.DrawText(labelText, new Point(badgeX + 5, 3.5));
            DrawMarkerTriangle(context, px, ActualHeight - 1, PlayheadBrush);
        }

        if (hoverSeconds is { } hover && hover >= viewStartSeconds && hover <= viewEndSeconds)
        {
            var hx = plotLeft + (hover - viewStartSeconds) / duration * plotWidth;
            DrawMarkerTriangle(context, hx, ActualHeight - 1, HoverMarkerBrush);
        }
    }

    internal static IReadOnlyList<double> ComputeNiceTicks(double start, double end)
    {
        var span = end - start;
        if (!double.IsFinite(span) || span <= 0) return [start];
        double[] steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
        var target = span / 6.0;
        var step = steps.FirstOrDefault(s => s >= target);
        if (step <= 0) step = Math.Ceiling(target / 3600.0) * 3600.0;
        var first = Math.Ceiling(start / step) * step;
        var ticks = new List<double>();
        for (var value = first; value <= end + 1e-9; value += step)
            ticks.Add(Math.Min(end, value));
        if (ticks.Count == 0 || ticks[0] > start + step * 0.15) ticks.Insert(0, start);
        return ticks;
    }

    private static void DrawMarkerTriangle(DrawingContext context, double x, double bottom, Brush brush)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            ctx.BeginFigure(new Point(x - 4, bottom - 6), true, true);
            ctx.LineTo(new Point(x + 4, bottom - 6), true, false);
            ctx.LineTo(new Point(x, bottom), true, false);
        }
        geo.Freeze();
        context.DrawGeometry(brush, null, geo);
    }

    private static T Freeze<T>(T freezable) where T : Freezable
    {
        if (freezable.CanFreeze) freezable.Freeze();
        return freezable;
    }
}
