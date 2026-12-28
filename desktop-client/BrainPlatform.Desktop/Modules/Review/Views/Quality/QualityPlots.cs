using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Quality;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views.Quality;

public abstract class QualityPlot : FrameworkElement
{
    private static readonly Typeface NormalFace = new("Microsoft YaHei UI");
    private static readonly Typeface BoldFace = new(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal);
    private static readonly SolidColorBrush DefaultInk = Freeze(new SolidColorBrush(Color.FromRgb(100, 116, 139)));

    protected static DependencyProperty Input<T, TOwner>(string key) =>
        DependencyProperty.Register(key, typeof(T), typeof(TOwner),
            new FrameworkPropertyMetadata(default(T), FrameworkPropertyMetadataOptions.AffectsRender));

    protected void Text(DrawingContext dc, string text, double x, double y, double size = 11, Brush? ink = null, bool bold = false)
    {
        var t = new FormattedText(text, CultureInfo.CurrentCulture, FlowDirection.LeftToRight,
            bold ? BoldFace : NormalFace, size, ink ?? DefaultInk, VisualTreeHelper.GetDpi(this).PixelsPerDip);
        dc.DrawText(t, new Point(x - t.Width / 2, y - t.Height / 2));
    }

    protected void TextRight(DrawingContext dc, string text, double rightX, double y, double size = 10.5, Brush? ink = null)
    {
        var t = new FormattedText(text, CultureInfo.CurrentCulture, FlowDirection.LeftToRight,
            NormalFace, size, ink ?? DefaultInk, VisualTreeHelper.GetDpi(this).PixelsPerDip);
        dc.DrawText(t, new Point(rightX - t.Width, y - t.Height / 2));
    }

    protected static T Freeze<T>(T freezable) where T : Freezable
    {
        if (freezable.CanFreeze) freezable.Freeze();
        return freezable;
    }
}

public sealed class QualityMap : QualityPlot
{
    public static readonly DependencyProperty ChannelsProperty = Input<IReadOnlyList<SignalQualityChannelSummaryDto>, QualityMap>(nameof(Channels));
    public static readonly DependencyProperty MetricProperty = Input<QualityScale, QualityMap>(nameof(Metric));
    public IReadOnlyList<SignalQualityChannelSummaryDto>? Channels { get => (IReadOnlyList<SignalQualityChannelSummaryDto>?)GetValue(ChannelsProperty); set => SetValue(ChannelsProperty, value); }
    public QualityScale? Metric { get => (QualityScale?)GetValue(MetricProperty); set => SetValue(MetricProperty, value); }
    public bool After { get; set; }

    private static readonly SolidColorBrush ShadowBrush = Freeze(new SolidColorBrush(Color.FromArgb(20, 15, 23, 42)));
    private static readonly SolidColorBrush NodeShadowBrush = Freeze(new SolidColorBrush(Color.FromArgb(36, 15, 23, 42)));
    private static readonly SolidColorBrush EarFillBrush = Freeze(new SolidColorBrush(Color.FromRgb(248, 250, 252)));
    private static readonly SolidColorBrush SideBadgeFill = Freeze(new SolidColorBrush(Color.FromRgb(241, 245, 249)));
    private static readonly SolidColorBrush SideBadgeInk = Freeze(new SolidColorBrush(Color.FromRgb(71, 85, 105)));
    private static readonly SolidColorBrush DarkTextBrush = Freeze(new SolidColorBrush(Color.FromRgb(15, 23, 42)));
    private static readonly Pen HeadEdgePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(148, 163, 184))), 1.5));
    private static readonly Pen GuidePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(226, 232, 240))), 0.9) { DashStyle = DashStyles.Dash });
    private static readonly Pen RimPen = Freeze(new Pen(Brushes.White, 1.5));
    private static readonly Pen HoverPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(15, 23, 42))), 2.0));
    private static readonly RadialGradientBrush HeadFillBrush = Freeze(new RadialGradientBrush(
        Color.FromRgb(255, 255, 255), Color.FromRgb(241, 245, 249)) { Center = new Point(0.42, 0.35), GradientOrigin = new Point(0.42, 0.35), RadiusX = 0.72, RadiusY = 0.72 });

    private readonly List<(Point Position, double Radius, string Label)> points = [];
    private int hoveredIndex = -1;

    protected override void OnRender(DrawingContext dc)
    {
        points.Clear();
        dc.DrawRectangle(Brushes.Transparent, null, new Rect(RenderSize));
        if (Metric is null || Channels is null) return;
        var cx = ActualWidth / 2;
        var cy = ActualHeight / 2 + 6;
        var r = Math.Min(cx - 34, cy - 28);
        if (r < 8) return;

        // Soft head shadow + anatomical nose & ears
        dc.DrawEllipse(ShadowBrush, null, new Point(cx, cy + 3), r + 1.5, r + 1.5);
        foreach (var side in new[] { -1, 1 })
            dc.DrawEllipse(EarFillBrush, HeadEdgePen, new Point(cx + side * r, cy), r * 0.068, r * 0.165);

        var nose = new StreamGeometry();
        using (var ctx = nose.Open())
        {
            ctx.BeginFigure(new Point(cx - r * 0.11, cy - r * 0.992), true, true);
            ctx.QuadraticBezierTo(new Point(cx, cy - r * 1.155), new Point(cx + r * 0.11, cy - r * 0.992), true, false);
        }
        nose.Freeze();
        dc.DrawGeometry(EarFillBrush, HeadEdgePen, nose);

        // Main head contour & subtle anatomical reference crosshairs
        dc.DrawEllipse(HeadFillBrush, HeadEdgePen, new Point(cx, cy), r, r);
        dc.DrawLine(GuidePen, new Point(cx, cy - r + 6), new Point(cx, cy + r - 6));
        dc.DrawLine(GuidePen, new Point(cx - r + 6, cy), new Point(cx + r - 6, cy));

        // Left / Right micro pills
        foreach (var (text, x) in new[] { ("左", cx - r - 21), ("右", cx + r + 21) })
        {
            dc.DrawRoundedRectangle(SideBadgeFill, null, new Rect(x - 10, cy - 9, 20, 18), 5, 5);
            Text(dc, text, x, cy, 10, SideBadgeInk, bold: true);
        }

        if (!After && Metric.Metric == QualityMetric.Reject)
        {
            Text(dc, "原始信号不执行拒收", cx, cy, 12);
            return;
        }
        var sites = Channels.Where(c => c.MapCoordinates is { Length: 2 }).ToList();
        if (sites.Count == 0) Text(dc, "无可靠电极位置", cx, cy, 12);

        for (var i = 0; i < sites.Count; i++)
        {
            var c = sites[i];
            var xy = c.MapCoordinates!;
            var pos = new Point(cx + xy[0] * r, cy + xy[1] * r);
            var value = Metric.ChannelValue(c, After);
            var hex = Metric.Color(value);
            var radius = Math.Clamp(r * (sites.Count > 32 ? 0.075 : 0.132), 5, 20);
            var fill = (Color)ColorConverter.ConvertFromString(hex);
            var fillBrush = Freeze(new SolidColorBrush(fill));

            dc.DrawEllipse(NodeShadowBrush, null, new Point(pos.X, pos.Y + 1.5), radius, radius);
            dc.DrawEllipse(fillBrush, i == hoveredIndex ? HoverPen : RimPen, pos, radius, radius);

            if (radius >= 10 && sites.Count <= 40)
            {
                var lum = 0.299 * fill.R + 0.587 * fill.G + 0.114 * fill.B;
                Text(dc, c.Site ?? "", pos.X, pos.Y, Math.Min(10.5, radius * 0.72), lum < 145 ? Brushes.White : DarkTextBrush, bold: true);
            }
            var detail = value is double v ? $"{v:0.##} {Metric.Unit}" : SignalQualityFormatting.TranslateReason(
                Metric.Metric == QualityMetric.Line ? After ? c.ProcessedLineNoiseReason : c.RawLineNoiseReason : null);
            points.Add((pos, radius, $"{c.Channel}  ·  {Metric.Title}  {detail}"));
        }
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        var p = e.GetPosition(this);
        var nextIndex = -1;
        var bestDist = double.PositiveInfinity;
        for (var i = 0; i < points.Count; i++)
        {
            var d = (points[i].Position - p).Length;
            if (d <= points[i].Radius + 5 && d < bestDist)
            {
                bestDist = d;
                nextIndex = i;
            }
        }
        if (nextIndex == hoveredIndex) return;
        hoveredIndex = nextIndex;
        ToolTip = hoveredIndex >= 0 ? points[hoveredIndex].Label : null;
        Cursor = hoveredIndex >= 0 ? Cursors.Hand : Cursors.Arrow;
        InvalidateVisual();
    }

    protected override void OnMouseLeave(MouseEventArgs e)
    {
        if (hoveredIndex < 0) return;
        hoveredIndex = -1;
        ToolTip = null;
        Cursor = Cursors.Arrow;
        InvalidateVisual();
    }
}

public sealed class QualityCurve : QualityPlot
{
    public static readonly DependencyProperty TraceProperty = Input<QualityTrace, QualityCurve>(nameof(Trace));
    public QualityTrace? Trace { get => (QualityTrace?)GetValue(TraceProperty); set => SetValue(TraceProperty, value); }
    public bool Spectrum { get; set; }
    public static readonly DependencyProperty LogAxisProperty = Input<bool, QualityCurve>(nameof(LogAxis));
    public bool LogAxis { get => (bool)GetValue(LogAxisProperty); set => SetValue(LogAxisProperty, value); }
    public static readonly DependencyProperty CenterProperty = Input<bool, QualityCurve>(nameof(Center));
    public bool Center { get => (bool)GetValue(CenterProperty); set => SetValue(CenterProperty, value); }

    private static readonly Pen FramePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(226, 232, 240))), 1.0));
    private static readonly Pen GridPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(241, 245, 249))), 1.0));
    private static readonly Pen RawPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromArgb(204, 37, 99, 235))), 1.35) { LineJoin = PenLineJoin.Round });
    private static readonly Pen ProcPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(13, 148, 136))), 1.6) { LineJoin = PenLineJoin.Round });

    protected override void OnRender(DrawingContext dc)
    {
        if (Trace is not { Data: var data } trace || ActualWidth < 160 || ActualHeight < 60) return;
        var count = Spectrum ? data.FreqHz.Length : data.RawUv.Length;
        if (count < 2) return;
        double? Read(int i, bool after)
        {
            if (Spectrum)
            {
                var power = after ? data.ProcessedPsdUv2Hz[i] : data.RawPsdUv2Hz[i];
                return !LogAxis ? power : power > 0 ? Math.Log10(power) : null;
            }
            return after ? data.ProcessedUv[i] - (Center ? data.ProcessedMeanUv ?? 0 : 0)
                : data.RawUv[i] - (Center ? data.RawMeanUv ?? 0 : 0);
        }
        double Time(int i) => Spectrum ? data.FreqHz[i] : trace.StartS + i / trace.Rate;
        var start = Time(0);
        var end = Time(count - 1);
        double min = 0, max = 0;
        foreach (bool after in new[] { false, true })
        for (int i = 0; i < count; i++)
            if (Read(i, after) is double v) { min = Math.Min(v, min); max = Math.Max(v, max); }
        if (max <= min) max = min + 1;
        if (end <= start) return;

        const double left = 72;
        const double top = 12;
        var width = ActualWidth - left - 18;
        var height = ActualHeight - top - 28;
        var plotRect = new Rect(left, top, width, height);
        dc.DrawRoundedRectangle(Brushes.White, FramePen, plotRect, 6, 6);

        for (int j = 0; j <= 4; j++)
        {
            var t = j * 0.25;
            var y = top + height * t;
            var x = left + width * t;
            if (j > 0 && j < 4)
            {
                dc.DrawLine(GridPen, new Point(left, y), new Point(left + width, y));
                dc.DrawLine(GridPen, new Point(x, top), new Point(x, top + height));
            }
            var label = max - (max - min) * t;
            TextRight(dc, LogAxis ? Math.Pow(10, label).ToString("G3") : label.ToString("G4"), left - 8, y, 10);
            Text(dc, $"{start + t * (end - start):0.##} {(Spectrum ? "Hz" : "s")}", x, top + height + 15, 10);
        }

        dc.PushClip(new RectangleGeometry(plotRect));
        foreach (bool after in new[] { false, true })
        {
            var line = new StreamGeometry();
            using (var ctx = line.Open())
            {
                bool gap = true;
                for (int i = 0; i < count; i++)
                {
                    if (Read(i, after) is not double value) { gap = true; continue; }
                    var point = new Point(left + width * (Time(i) - start) / (end - start), top + height * (max - value) / (max - min));
                    if (gap) ctx.BeginFigure(point, false, false);
                    else ctx.LineTo(point, true, false);
                    gap = false;
                }
            }
            line.Freeze();
            dc.DrawGeometry(null, after ? ProcPen : RawPen, line);
        }
        dc.Pop();
    }
}
