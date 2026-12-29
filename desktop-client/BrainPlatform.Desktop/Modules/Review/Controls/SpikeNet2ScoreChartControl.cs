using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Controls;

/// <summary>Smooth scientific score-trend chart with chart-only wheel zoom/pan and unified EEG viewport overlay.</summary>
public sealed partial class SpikeNet2ScoreChartControl : FrameworkElement
{
    public static readonly DependencyProperty ScoresProperty = DependencyProperty.Register(
        nameof(Scores), typeof(IReadOnlyList<SpikeNet2WindowScoreDto>), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(Array.Empty<SpikeNet2WindowScoreDto>(),
            FrameworkPropertyMetadataOptions.AffectsRender, OnScoresChanged));

    public static readonly DependencyProperty CandidatesProperty = DependencyProperty.Register(
        nameof(Candidates), typeof(IEnumerable<SpikeNet2CandidateEventDto>), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ThresholdProperty = DependencyProperty.Register(
        nameof(Threshold), typeof(double), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(0.5, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty CursorSecondsProperty = DependencyProperty.Register(
        nameof(CursorSeconds), typeof(double), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(0.0, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty TotalDurationSecondsProperty = DependencyProperty.Register(
        nameof(TotalDurationSeconds), typeof(double), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(0.0, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty TimeDisplayProperty = DependencyProperty.Register(
        nameof(TimeDisplay), typeof(RecordingTimeDisplayContext), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    private static readonly Brush GridBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xE5, 0xE7, 0xEB)));
    private static readonly Brush SuppressedBandBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xEE, 0xF2, 0xF7)));
    private static readonly Brush CurveBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x5B, 0x8E, 0xC9)));
    private static readonly Brush CurveAreaBrush = Freeze(new SolidColorBrush(Color.FromArgb(0x16, 0x5B, 0x8E, 0xC9)));
    private static readonly Pen GuidePen = FreezePen(new Pen(GridBrush, 1.0));
    private static readonly Pen ScorePen = FreezePen(new Pen(CurveBrush, 1.8));
    private static readonly Pen ThresholdPen = FreezePen(new Pen(new SolidColorBrush(Color.FromRgb(0x94, 0xA3, 0xB8)), 1.1) { DashStyle = DashStyles.Dash });
    private static readonly Brush CursorBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x05, 0x96, 0x69)));
    private static readonly Pen CursorPen = FreezePen(new Pen(CursorBrush, 1.5) { DashStyle = DashStyles.Dash });
    private static readonly Brush CandidateBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xE0, 0x52, 0x52)));
    private static readonly Pen CandidateHaloPen = FreezePen(new Pen(Brushes.White, 1.6));
    private static readonly Brush LabelBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)));
    private static readonly Brush ScrollTrackBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xF1, 0xF5, 0xF9)));
    private static readonly Brush ScrollThumbBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x94, 0xA3, 0xB8)));
    private static readonly Typeface LabelFont = new("Segoe UI");

    private const double PadLeft = 34;
    private const double PadRight = 10;
    private const double PadTop = 8;
    private const double PadBottom = 22;

    private readonly ReviewTimeViewportZoom zoom = new();
    private double lastFullStart;
    private double lastFullEnd;

    public SpikeNet2ScoreChartControl()
    {
        Cursor = Cursors.Hand;
        ClipToBounds = true;
        Unloaded += (_, _) => CancelPointer();
    }

    public event Action<double>? SeekRequested;
    public event Action<bool, string>? ViewportChanged;

    public IReadOnlyList<SpikeNet2WindowScoreDto> Scores
    {
        get => (IReadOnlyList<SpikeNet2WindowScoreDto>)GetValue(ScoresProperty);
        set => SetValue(ScoresProperty, value);
    }

    public IEnumerable<SpikeNet2CandidateEventDto>? Candidates
    {
        get => (IEnumerable<SpikeNet2CandidateEventDto>?)GetValue(CandidatesProperty);
        set => SetValue(CandidatesProperty, value);
    }

    public double Threshold
    {
        get => (double)GetValue(ThresholdProperty);
        set => SetValue(ThresholdProperty, value);
    }

    public double CursorSeconds
    {
        get => (double)GetValue(CursorSecondsProperty);
        set => SetValue(CursorSecondsProperty, value);
    }

    public double TotalDurationSeconds
    {
        get => (double)GetValue(TotalDurationSecondsProperty);
        set => SetValue(TotalDurationSecondsProperty, value);
    }

    public RecordingTimeDisplayContext? TimeDisplay
    {
        get => (RecordingTimeDisplayContext?)GetValue(TimeDisplayProperty);
        set => SetValue(TimeDisplayProperty, value);
    }

    private static void OnScoresChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is not SpikeNet2ScoreChartControl chart) return;
        var (fullStart, fullEnd) = chart.ResolveFullRange();
        if (Math.Abs(fullStart - chart.lastFullStart) > 1e-6 || Math.Abs(fullEnd - chart.lastFullEnd) > 1e-6)
        {
            chart.lastFullStart = fullStart;
            chart.lastFullEnd = fullEnd;
            chart.zoom.Reset(fullStart, fullEnd);
            chart.NotifyViewport();
        }
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        var w = Math.Max(1.0, ActualWidth);
        var h = Math.Max(1.0, ActualHeight);
        dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, w, h));

        var plotW = Math.Max(1.0, w - PadLeft - PadRight);
        var plotH = Math.Max(1.0, h - PadTop - PadBottom);
        var baseLineY = PadTop + plotH;

        var (fullStart, fullEnd) = ResolveFullRange();
        var (xMin, xMax) = zoom.EffectiveRange(fullStart, fullEnd);
        var span = Math.Max(1e-6, xMax - xMin);
        double ToX(double s) => PadLeft + Math.Clamp((s - xMin) / span, 0.0, 1.0) * plotW;
        double ToY(double v) => PadTop + (1.0 - Math.Clamp(v, 0.0, 1.0)) * plotH;

        dc.PushClip(new RectangleGeometry(new Rect(PadLeft, PadTop, plotW, plotH)));

        var scores = Scores;
        // One-second scoring windows overlap the viewport by up to half a second.
        var first = scores is null ? 0 : Math.Max(0, LowerBoundCenter(scores, xMin - 0.5) - 2);
        var end = scores is null ? 0 : Math.Min(scores.Count, LowerBoundCenter(scores, xMax + 0.5) + 2);
        if (scores is { Count: > 0 })
        {
            for (var i = first; i < end; i++)
            {
                var win = scores[i];
                if (win.IsValid && win.Score.HasValue && win.SuppressedChannelCount == 0) continue;
                if (win.EndSeconds <= xMin || win.StartSeconds >= xMax) continue;
                var rx = ToX(win.StartSeconds);
                var rw = Math.Max(1.0, ToX(win.EndSeconds) - rx);
                dc.DrawRectangle(SuppressedBandBrush, null, new Rect(rx, PadTop, rw, plotH));
            }
        }

        foreach (var yVal in new[] { 0.0, 0.2, 0.4, 0.6, 0.8, 1.0 })
        {
            var y = ToY(yVal);
            dc.DrawLine(GuidePen, new Point(PadLeft, y), new Point(PadLeft + plotW, y));
        }

        var clampedThr = Math.Clamp(Threshold, 0.0, 1.0);
        var thrY = ToY(clampedThr);
        dc.DrawLine(ThresholdPen, new Point(PadLeft, thrY), new Point(PadLeft + plotW, thrY));

        if (scores is { Count: > 0 })
        {
            var segment = new List<Point>();
            void FlushSegment()
            {
                if (segment.Count == 1) dc.DrawEllipse(CurveBrush, CandidateHaloPen, segment[0], 4.2, 4.2);
                else if (segment.Count > 1) DrawSmoothSegment(dc, segment, PadTop, baseLineY);
                segment.Clear();
            }

            for (var i = first; i < end; i++)
            {
                var win = scores[i];
                if (!win.IsValid || !win.Score.HasValue) { FlushSegment(); continue; }
                segment.Add(new Point(PadLeft + ((0.5 * (win.StartSeconds + win.EndSeconds) - xMin) / span) * plotW, ToY(win.Score.Value)));
            }
            FlushSegment();
        }

        if (Candidates is not null)
        {
            foreach (var cand in Candidates)
            {
                if (cand.RepresentativeTimeSeconds < xMin || cand.RepresentativeTimeSeconds > xMax) continue;
                var pt = new Point(ToX(cand.RepresentativeTimeSeconds), ToY(cand.PeakScore));
                dc.DrawEllipse(CandidateBrush, CandidateHaloPen, pt, 4.2, 4.2);
            }
        }

        dc.Pop();

        // Unified waveform vertical cursor line with crisp top triangle cap
        if (plotW > 4 && CursorSeconds >= xMin && CursorSeconds <= xMax)
        {
            var curX = ToX(CursorSeconds);
            dc.DrawLine(CursorPen, new Point(curX, PadTop), new Point(curX, baseLineY));
            var cap = new StreamGeometry();
            using (var ctx = cap.Open())
            {
                ctx.BeginFigure(new Point(curX - 4.0, PadTop - 4.0), true, true);
                ctx.LineTo(new Point(curX + 4.0, PadTop - 4.0), true, false);
                ctx.LineTo(new Point(curX, PadTop + 1.0), true, false);
            }
            cap.Freeze();
            dc.DrawGeometry(CursorBrush, null, cap);
        }

        foreach (var yVal in new[] { 0.0, 0.2, 0.4, 0.6, 0.8, 1.0 })
            DrawText(dc, yVal.ToString("0.0", CultureInfo.InvariantCulture), 4, ToY(yVal) - 6, 9.5, LabelBrush);
        var onGridTick = new[] { 0.0, 0.2, 0.4, 0.6, 0.8, 1.0 }.Any(t => Math.Abs(t - clampedThr) < 0.04);
        if (!onGridTick)
            DrawText(dc, clampedThr.ToString("0.00", CultureInfo.InvariantCulture), 2, thrY - 6, 9.0, LabelBrush);

        var tickCount = span < 10 ? 3 : Math.Max(2, Math.Min(5, (int)(plotW / 80)));
        for (var i = 0; i < tickCount; i++)
        {
            var t = xMin + (span * i / (tickCount - 1));
            var x = ToX(t);
            var text = FormatTick(t, span);
            var alignX = i == 0 ? x : (i == tickCount - 1 ? Math.Max(PadLeft, x - 44) : Math.Max(PadLeft, x - 22));
            DrawText(dc, text, alignX, baseLineY + 4, 9.5, LabelBrush);
        }

        // Slim overview scrollbar thumb when zoomed
        if (zoom.IsZoomed && fullEnd > fullStart)
        {
            var fullSpan = fullEnd - fullStart;
            var trackY = baseLineY + 18;
            dc.DrawRoundedRectangle(ScrollTrackBrush, null, new Rect(PadLeft, trackY, plotW, 3), 1.5, 1.5);
            var tx = PadLeft + Math.Clamp((xMin - fullStart) / fullSpan, 0, 1) * plotW;
            var tw = Math.Max(16.0, Math.Clamp(span / fullSpan, 0, 1) * plotW);
            if (tx + tw > PadLeft + plotW) tx = PadLeft + plotW - tw;
            dc.DrawRoundedRectangle(ScrollThumbBrush, null, new Rect(tx, trackY, tw, 3), 1.5, 1.5);
        }
    }

    private string FormatTick(double seconds, double span)
    {
        if (TimeDisplay is { } context)
            return context.IsClockTime ? context.FormatAxis(seconds) : context.FormatPoint(seconds);
        return span < 10 ? $"{seconds:0.00} s" : TimeSpan.FromSeconds(Math.Max(0, seconds)).ToString(@"hh\:mm\:ss");
    }

    private static void DrawSmoothSegment(DrawingContext dc, List<Point> pts, double minY, double maxY)
    {
        var areaGeom = new StreamGeometry();
        using (var ac = areaGeom.Open())
        {
            ac.BeginFigure(new Point(pts[0].X, maxY), true, false);
            ac.LineTo(pts[0], false, false);
            for (var i = 0; i < pts.Count - 1; i++)
            {
                var p0 = i > 0 ? pts[i - 1] : pts[i];
                var p1 = pts[i];
                var p2 = pts[i + 1];
                var p3 = i + 2 < pts.Count ? pts[i + 2] : pts[i + 1];
                var c1 = new Point(p1.X + (p2.X - p0.X) / 6.0, Math.Clamp(p1.Y + (p2.Y - p0.Y) / 6.0, minY, maxY));
                var c2 = new Point(p2.X - (p3.X - p1.X) / 6.0, Math.Clamp(p2.Y - (p3.Y - p1.Y) / 6.0, minY, maxY));
                ac.BezierTo(c1, c2, p2, true, false);
            }
            ac.LineTo(new Point(pts[^1].X, maxY), false, false);
        }
        areaGeom.Freeze();
        dc.DrawGeometry(CurveAreaBrush, ScorePen, areaGeom);
    }

    private static int LowerBoundCenter(IReadOnlyList<SpikeNet2WindowScoreDto> scores, double seconds)
    {
        int low = 0, high = scores.Count;
        while (low < high)
        {
            var mid = low + (high - low) / 2;
            var win = scores[mid];
            if ((win.StartSeconds + win.EndSeconds) * 0.5 < seconds) low = mid + 1;
            else high = mid;
        }
        return low;
    }

    private (double Min, double Max) ResolveFullRange()
    {
        if (Scores is { Count: > 0 } scores)
        {
            var min = scores[0].StartSeconds;
            var max = scores[^1].EndSeconds;
            if (max > min) return (min, max);
        }
        return (0.0, TotalDurationSeconds > 0 ? TotalDurationSeconds : 1.0);
    }

    private void DrawText(DrawingContext dc, string text, double x, double y, double size, Brush brush)
    {
        var formatted = new FormattedText(
            text, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
            LabelFont, size, brush, VisualTreeHelper.GetDpi(this).PixelsPerDip);
        dc.DrawText(formatted, new Point(x, y));
    }

    private static Brush Freeze(Brush b) { b.Freeze(); return b; }
    private static Pen FreezePen(Pen p) { p.Freeze(); return p; }
}
