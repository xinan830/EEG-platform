using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Controls;

/// <summary>Compact scientific score-trend chart with gap shading, candidate markers, and cursor.</summary>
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

    private static readonly Brush GridBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0)));
    private static readonly Brush GapBrush = Freeze(new SolidColorBrush(Color.FromArgb(0x88, 0xE2, 0xE8, 0xF0)));
    private static readonly Pen GuidePen = FreezePen(new Pen(GridBrush, 1.0));
    private static readonly Pen ScorePen = FreezePen(new Pen(new SolidColorBrush(Color.FromRgb(0x1E, 0x3A, 0x8A)), 1.5));
    private static readonly Pen ThresholdPen = FreezePen(new Pen(new SolidColorBrush(Color.FromRgb(0xD9, 0x77, 0x06)), 1.2) { DashStyle = DashStyles.Dash });
    private static readonly Pen CursorPen = FreezePen(new Pen(new SolidColorBrush(Color.FromRgb(0x05, 0x96, 0x69)), 1.5) { DashStyle = DashStyles.Dash });
    private static readonly Brush CandidateBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xDC, 0x26, 0x26)));
    private static readonly Brush LabelBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)));
    private static readonly Typeface LabelFont = new("Segoe UI");

    private const double PadLeft = 34;
    private const double PadRight = 10;
    private const double PadTop = 10;
    private const double PadBottom = 22;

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
        dc.DrawRectangle(Brushes.White, new Pen(GridBrush, 1.0), new Rect(0, 0, w, h));

        var plotW = Math.Max(1.0, w - PadLeft - PadRight);
        var plotH = Math.Max(1.0, h - PadTop - PadBottom);
        var plotRect = new Rect(PadLeft, PadTop, plotW, plotH);

        foreach (var yVal in new[] { 0.0, 0.5, 1.0 })
        {
            var y = PadTop + (1.0 - yVal) * plotH;
            dc.DrawLine(GuidePen, new Point(PadLeft, y), new Point(PadLeft + plotW, y));
            DrawText(dc, yVal.ToString("0.0", CultureInfo.InvariantCulture), 4, y - 6, 9.5);
        }

        var (xMin, xMax) = ResolveRange();
        var span = Math.Max(1e-6, xMax - xMin);
        double ToX(double s) => PadLeft + Math.Clamp((s - xMin) / span, 0.0, 1.0) * plotW;
        double ToY(double v) => PadTop + (1.0 - Math.Clamp(v, 0.0, 1.0)) * plotH;

        var scores = Scores;
        if (scores is { Count: > 0 })
        {
            foreach (var win in scores)
            {
                if (win.IsValid && win.Score.HasValue) continue;
                var rx = ToX(win.StartSeconds);
                var rw = Math.Max(1.0, ToX(win.EndSeconds) - rx);
                dc.DrawRectangle(GapBrush, null, new Rect(rx, PadTop, rw, plotH));
            }

            var geom = new StreamGeometry();
            using (var ctx = geom.Open())
            {
                var open = false;
                foreach (var win in scores)
                {
                    if (!win.IsValid || !win.Score.HasValue)
                    {
                        open = false;
                        continue;
                    }
                    var pt = new Point(ToX(0.5 * (win.StartSeconds + win.EndSeconds)), ToY(win.Score.Value));
                    if (!open) { ctx.BeginFigure(pt, false, false); open = true; }
                    else ctx.LineTo(pt, true, false);
                }
            }
            geom.Freeze();
            dc.DrawGeometry(null, ScorePen, geom);
        }
        else
        {
            DrawText(dc, "暂无逐窗分数（完成扫描后显示）", PadLeft + 10, PadTop + plotH * 0.4, 11);
        }

        var thrY = ToY(Threshold);
        dc.DrawLine(ThresholdPen, new Point(PadLeft, thrY), new Point(PadLeft + plotW, thrY));

        if (Candidates is not null)
        {
            foreach (var cand in Candidates)
            {
                var cx = ToX(cand.RepresentativeTimeSeconds);
                var cy = ToY(cand.PeakScore);
                dc.DrawEllipse(CandidateBrush, null, new Point(cx, cy), 3.2, 3.2);
            }
        }

        if (plotRect.Width > 4 && CursorSeconds >= xMin && CursorSeconds <= xMax)
        {
            var curX = ToX(CursorSeconds);
            dc.DrawLine(CursorPen, new Point(curX, PadTop), new Point(curX, PadTop + plotH));
        }

        var tickCount = Math.Max(2, Math.Min(6, (int)(plotW / 75)));
        for (var i = 0; i < tickCount; i++)
        {
            var t = xMin + (span * i / (tickCount - 1));
            var x = ToX(t);
            var text = TimeSpan.FromSeconds(Math.Max(0, t)).ToString(@"hh\:mm\:ss");
            var alignX = i == tickCount - 1 ? Math.Max(PadLeft, x - 46) : x;
            DrawText(dc, text, alignX, PadTop + plotH + 4, 9.5);
        }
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

    private void DrawText(DrawingContext dc, string text, double x, double y, double size)
    {
        var formatted = new FormattedText(
            text, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
            LabelFont, size, LabelBrush, VisualTreeHelper.GetDpi(this).PixelsPerDip);
        dc.DrawText(formatted, new Point(x, y));
    }

    private static Brush Freeze(Brush b) { b.Freeze(); return b; }
    private static Pen FreezePen(Pen p) { p.Freeze(); return p; }
}
