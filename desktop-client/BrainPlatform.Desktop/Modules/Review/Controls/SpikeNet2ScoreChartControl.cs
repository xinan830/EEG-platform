using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Controls;

/// <summary>Smooth scientific score-trend chart matching the refined SpikeNet2 review layout.</summary>
public sealed class SpikeNet2ScoreChartControl : FrameworkElement
{
    public static readonly DependencyProperty ScoresProperty = DependencyProperty.Register(
        nameof(Scores), typeof(IReadOnlyList<SpikeNet2WindowScoreDto>), typeof(SpikeNet2ScoreChartControl),
        new FrameworkPropertyMetadata(Array.Empty<SpikeNet2WindowScoreDto>(), FrameworkPropertyMetadataOptions.AffectsRender));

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

    private static readonly Brush GridBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xE5, 0xE7, 0xEB)));
    private static readonly Brush SuppressedBandBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xEE, 0xF2, 0xF7)));
    private static readonly Brush CurveBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x5B, 0x8E, 0xC9)));
    private static readonly Brush CurveAreaBrush = Freeze(new SolidColorBrush(Color.FromArgb(0x16, 0x5B, 0x8E, 0xC9)));
    private static readonly Pen GuidePen = FreezePen(new Pen(GridBrush, 1.0));
    private static readonly Pen ScorePen = FreezePen(new Pen(CurveBrush, 1.8));
    private static readonly Pen ThresholdPen = FreezePen(new Pen(new SolidColorBrush(Color.FromRgb(0x94, 0xA3, 0xB8)), 1.1) { DashStyle = DashStyles.Dash });
    private static readonly Pen CursorPen = FreezePen(new Pen(new SolidColorBrush(Color.FromRgb(0x10, 0xB9, 0x81)), 1.3) { DashStyle = DashStyles.Dash });
    private static readonly Brush CandidateBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xE0, 0x52, 0x52)));
    private static readonly Pen CandidateHaloPen = FreezePen(new Pen(Brushes.White, 1.6));
    private static readonly Brush LabelBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)));
    private static readonly Typeface LabelFont = new("Segoe UI");

    private const double PadLeft = 34;
    private const double PadRight = 10;
    private const double PadTop = 8;
    private const double PadBottom = 20;

    public SpikeNet2ScoreChartControl()
    {
        Cursor = Cursors.Hand;
        ClipToBounds = true;
    }

    public event Action<double>? SeekRequested;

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

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        var (xMin, xMax) = ResolveRange();
        var plotW = Math.Max(1.0, ActualWidth - PadLeft - PadRight);
        var pt = e.GetPosition(this);
        if (pt.X < PadLeft || pt.X > PadLeft + plotW || xMax <= xMin) return;
        var ratio = Math.Clamp((pt.X - PadLeft) / plotW, 0.0, 1.0);
        SeekRequested?.Invoke(xMin + ratio * (xMax - xMin));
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

        var (xMin, xMax) = ResolveRange();
        var span = Math.Max(1e-6, xMax - xMin);
        double ToX(double s) => PadLeft + Math.Clamp((s - xMin) / span, 0.0, 1.0) * plotW;
        double ToY(double v) => PadTop + (1.0 - Math.Clamp(v, 0.0, 1.0)) * plotH;

        // Soft light-slate vertical bands for invalid or suppressed windows
        var scores = Scores;
        if (scores is { Count: > 0 })
        {
            foreach (var win in scores)
            {
                if (win.IsValid && win.Score.HasValue && win.SuppressedChannelCount == 0) continue;
                var rx = ToX(win.StartSeconds);
                var rw = Math.Max(1.0, ToX(win.EndSeconds) - rx);
                dc.DrawRectangle(SuppressedBandBrush, null, new Rect(rx, PadTop, rw, plotH));
            }
        }

        // Horizontal 0.0–1.0 gridlines
        foreach (var yVal in new[] { 0.0, 0.2, 0.4, 0.6, 0.8, 1.0 })
        {
            var y = ToY(yVal);
            dc.DrawLine(GuidePen, new Point(PadLeft, y), new Point(PadLeft + plotW, y));
            DrawText(dc, yVal.ToString("0.0", CultureInfo.InvariantCulture), 4, y - 6, 9.5, LabelBrush);
        }

        // Dashed threshold line + subtle Y-axis value when between grid ticks
        var clampedThr = Math.Clamp(Threshold, 0.0, 1.0);
        var thrY = ToY(clampedThr);
        dc.DrawLine(ThresholdPen, new Point(PadLeft, thrY), new Point(PadLeft + plotW, thrY));
        var onGridTick = new[] { 0.0, 0.2, 0.4, 0.6, 0.8, 1.0 }.Any(t => Math.Abs(t - clampedThr) < 0.04);
        if (!onGridTick)
            DrawText(dc, clampedThr.ToString("0.00", CultureInfo.InvariantCulture), 2, thrY - 6, 9.0, LabelBrush);

        // Smooth contiguous cubic Bezier curve segments
        if (scores is { Count: > 0 })
        {
            var segment = new List<Point>();
            void FlushSegment()
            {
                if (segment.Count == 1)
                {
                    dc.DrawEllipse(CurveBrush, CandidateHaloPen, segment[0], 4.2, 4.2);
                }
                else if (segment.Count > 1)
                {
                    DrawSmoothSegment(dc, segment, PadTop, baseLineY);
                }
                segment.Clear();
            }

            foreach (var win in scores)
            {
                if (!win.IsValid || !win.Score.HasValue)
                {
                    FlushSegment();
                    continue;
                }
                segment.Add(new Point(ToX(0.5 * (win.StartSeconds + win.EndSeconds)), ToY(win.Score.Value)));
            }
            FlushSegment();
        }

        // Coral-red candidate peak markers with white halo
        if (Candidates is not null)
        {
            foreach (var cand in Candidates)
            {
                var pt = new Point(ToX(cand.RepresentativeTimeSeconds), ToY(cand.PeakScore));
                dc.DrawEllipse(CandidateBrush, CandidateHaloPen, pt, 4.2, 4.2);
            }
        }

        // Emerald dashed vertical cursor line
        if (plotW > 4 && CursorSeconds >= xMin && CursorSeconds <= xMax)
        {
            var curX = ToX(CursorSeconds);
            dc.DrawLine(CursorPen, new Point(curX, PadTop), new Point(curX, baseLineY));
        }

        // Clean X-axis ticks
        var tickCount = span < 10 ? 3 : Math.Max(2, Math.Min(5, (int)(plotW / 80)));
        for (var i = 0; i < tickCount; i++)
        {
            var t = xMin + (span * i / (tickCount - 1));
            var x = ToX(t);
            var text = span < 10 ? $"{t:0.00} s" : TimeSpan.FromSeconds(Math.Max(0, t)).ToString(@"hh\:mm\:ss");
            var alignX = i == 0 ? x : (i == tickCount - 1 ? Math.Max(PadLeft, x - 40) : Math.Max(PadLeft, x - 20));
            DrawText(dc, text, alignX, baseLineY + 4, 9.5, LabelBrush);
        }
    }

    private static void DrawSmoothSegment(DrawingContext dc, List<Point> pts, double minY, double maxY)
    {
        var lineGeom = new StreamGeometry();
        var areaGeom = new StreamGeometry();
        using (var lc = lineGeom.Open())
        using (var ac = areaGeom.Open())
        {
            lc.BeginFigure(pts[0], false, false);
            ac.BeginFigure(new Point(pts[0].X, maxY), true, true);
            ac.LineTo(pts[0], false, false);

            for (var i = 0; i < pts.Count - 1; i++)
            {
                var p0 = i > 0 ? pts[i - 1] : pts[i];
                var p1 = pts[i];
                var p2 = pts[i + 1];
                var p3 = i + 2 < pts.Count ? pts[i + 2] : pts[i + 1];

                var c1 = new Point(p1.X + (p2.X - p0.X) / 6.0, Math.Clamp(p1.Y + (p2.Y - p0.Y) / 6.0, minY, maxY));
                var c2 = new Point(p2.X - (p3.X - p1.X) / 6.0, Math.Clamp(p2.Y - (p3.Y - p1.Y) / 6.0, minY, maxY));
                lc.BezierTo(c1, c2, p2, true, false);
                ac.BezierTo(c1, c2, p2, false, false);
            }
            ac.LineTo(new Point(pts[^1].X, maxY), false, false);
        }
        lineGeom.Freeze();
        areaGeom.Freeze();
        dc.DrawGeometry(CurveAreaBrush, null, areaGeom);
        dc.DrawGeometry(null, ScorePen, lineGeom);
    }

    private (double Min, double Max) ResolveRange()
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
