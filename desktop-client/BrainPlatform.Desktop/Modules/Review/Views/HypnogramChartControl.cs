using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>Draws a color-coded 30s AASM 5-stage step Hypnogram with playback cursor and click-to-seek.</summary>
public sealed class HypnogramChartControl : FrameworkElement
{
    public static readonly DependencyProperty EpochsProperty =
        DependencyProperty.Register(nameof(Epochs), typeof(IReadOnlyList<SleepStagingEpochDto>), typeof(HypnogramChartControl),
            new FrameworkPropertyMetadata(Array.Empty<SleepStagingEpochDto>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty CursorSecondsProperty =
        DependencyProperty.Register(nameof(CursorSeconds), typeof(double), typeof(HypnogramChartControl),
            new FrameworkPropertyMetadata(0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public event Action<double>? EpochClicked;

    private static readonly (string Stage, string Label, Color Color)[] Levels =
    {
        ("W", "W", Color.FromRgb(245, 158, 11)),
        ("R", "R", Color.FromRgb(239, 68, 68)),
        ("N1", "N1", Color.FromRgb(56, 189, 248)),
        ("N2", "N2", Color.FromRgb(37, 99, 235)),
        ("N3", "N3", Color.FromRgb(67, 56, 202)),
    };

    private static readonly Pen GridPen = CreatePen(Color.FromRgb(241, 245, 249), 1.0);
    private static readonly Pen TransitionPen = CreatePen(Color.FromRgb(203, 213, 225), 1.2);
    private static readonly Pen CursorPen = CreatePen(Color.FromRgb(220, 38, 38), 1.6);
    private static readonly Pen[] StagePens = Levels.Select(l => CreatePen(l.Color, 3.2)).ToArray();
    private static readonly Brush[] StageLabelBrushes = Levels.Select(l => (Brush)CreateBrush(l.Color)).ToArray();
    private static readonly Brush CurrentEpochBrush = CreateBrush(Color.FromArgb(26, 37, 99, 235));
    private static readonly Brush RemBandBrush = CreateBrush(Color.FromArgb(20, 239, 68, 68));
    private static readonly Brush AxisBrush = CreateBrush(Color.FromRgb(100, 116, 139));
    private static readonly Brush CursorDotBrush = CreateBrush(Color.FromRgb(220, 38, 38));

    private const double MarginLeft = 34;
    private const double MarginRight = 14;
    private const double MarginTop = 14;
    private const double MarginBottom = 24;

    public HypnogramChartControl()
    {
        Cursor = Cursors.Hand;
        ClipToBounds = true;
    }

    public IReadOnlyList<SleepStagingEpochDto> Epochs
    {
        get => (IReadOnlyList<SleepStagingEpochDto>)GetValue(EpochsProperty);
        set => SetValue(EpochsProperty, value);
    }

    public double CursorSeconds
    {
        get => (double)GetValue(CursorSecondsProperty);
        set => SetValue(CursorSecondsProperty, value);
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (Epochs is not { Count: > 0 } epochs) return;
        var plotWidth = ActualWidth - MarginLeft - MarginRight;
        if (plotWidth <= 4) return;
        var pos = e.GetPosition(this);
        var rel = Math.Clamp((pos.X - MarginLeft) / plotWidth, 0d, 0.999999d);
        var idx = Math.Clamp((int)Math.Floor(rel * epochs.Count), 0, epochs.Count - 1);
        EpochClicked?.Invoke(epochs[idx].StartSeconds);
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (Epochs is not { Count: > 0 } epochs) { ToolTip = null; return; }
        var plotWidth = ActualWidth - MarginLeft - MarginRight;
        if (plotWidth <= 4) return;
        var pos = e.GetPosition(this);
        if (pos.X < MarginLeft || pos.X > ActualWidth - MarginRight) { ToolTip = null; return; }
        var rel = Math.Clamp((pos.X - MarginLeft) / plotWidth, 0d, 0.999999d);
        var idx = Math.Clamp((int)Math.Floor(rel * epochs.Count), 0, epochs.Count - 1);
        var ep = epochs[idx];
        ToolTip = $"#{ep.EpochIndex + 1} · {FormatTime(ep.StartSeconds)} – {FormatTime(ep.EndSeconds)}\n判期: {ep.Stage} · 置信度: {ep.Confidence * 100.0:F0}% (点击跳转)";
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        var width = ActualWidth;
        var height = ActualHeight;
        if (width < 80 || height < 80) return;

        dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, width, height));
        var plotLeft = MarginLeft;
        var plotRight = width - MarginRight;
        var plotTop = MarginTop;
        var plotBottom = height - MarginBottom;
        var plotW = plotRight - plotLeft;
        var plotH = plotBottom - plotTop;
        if (plotW <= 10 || plotH <= 10) return;

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var labelFont = new Typeface(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal);
        var axisFont = new Typeface(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, FontWeights.Normal, FontStretches.Normal);
        var rowStep = plotH / (Levels.Length - 1);

        for (var i = 0; i < Levels.Length; i++)
        {
            var y = plotTop + i * rowStep;
            dc.DrawLine(GridPen, new Point(plotLeft, y), new Point(plotRight, y));
            var ft = new FormattedText(Levels[i].Label, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                labelFont, 11, StageLabelBrushes[i], dpi);
            dc.DrawText(ft, new Point(plotLeft - ft.Width - 8, y - ft.Height / 2));
        }

        if (Epochs is not { Count: > 0 } epochs) return;
        var totalDuration = epochs[^1].EndSeconds;
        if (totalDuration <= 0) return;

        var epochWidth = plotW / epochs.Count;
        for (var i = 0; i < epochs.Count; i++)
        {
            var ep = epochs[i];
            var x0 = plotLeft + i * epochWidth;
            if (ep.Stage == "R")
                dc.DrawRectangle(RemBandBrush, null, new Rect(x0, plotTop, Math.Max(1.0, epochWidth), plotH));
            if (CursorSeconds >= ep.StartSeconds && CursorSeconds < ep.EndSeconds)
                dc.DrawRectangle(CurrentEpochBrush, null, new Rect(x0, plotTop, Math.Max(1.0, epochWidth), plotH));
        }

        // Draw subtle vertical transitions first, then bold stage-colored horizontal segments
        for (var i = 1; i < epochs.Count; i++)
        {
            var prevY = plotTop + LevelIndex(epochs[i - 1].Stage) * rowStep;
            var currY = plotTop + LevelIndex(epochs[i].Stage) * rowStep;
            if (Math.Abs(prevY - currY) > 0.5)
            {
                var x = plotLeft + i * epochWidth;
                dc.DrawLine(TransitionPen, new Point(x, prevY), new Point(x, currY));
            }
        }
        for (var i = 0; i < epochs.Count; i++)
        {
            var level = LevelIndex(epochs[i].Stage);
            var y = plotTop + level * rowStep;
            var x0 = plotLeft + i * epochWidth;
            var x1 = plotLeft + (i + 1) * epochWidth;
            dc.DrawLine(StagePens[level], new Point(x0, y), new Point(x1, y));
        }

        if (CursorSeconds >= 0 && CursorSeconds <= totalDuration)
        {
            var cx = plotLeft + (CursorSeconds / totalDuration) * plotW;
            dc.DrawLine(CursorPen, new Point(cx, plotTop), new Point(cx, plotBottom));
            dc.DrawEllipse(CursorDotBrush, null, new Point(cx, plotTop), 3.5, 3.5);
        }

        const int ticks = 5;
        for (var t = 0; t <= ticks; t++)
        {
            var frac = (double)t / ticks;
            var tx = plotLeft + frac * plotW;
            var label = FormatTime(frac * totalDuration);
            var ft = new FormattedText(label, CultureInfo.InvariantCulture, FlowDirection.LeftToRight, axisFont, 10, AxisBrush, dpi);
            var drawX = Math.Clamp(tx - ft.Width / 2, plotLeft, plotRight - ft.Width);
            dc.DrawText(ft, new Point(drawX, plotBottom + 6));
        }
    }

    private static int LevelIndex(string stage) => stage switch
    {
        "W" => 0,
        "R" => 1,
        "N1" => 2,
        "N2" => 3,
        "N3" => 4,
        _ => 0,
    };

    private static string FormatTime(double seconds)
    {
        var ts = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return ts.TotalHours >= 1 ? ts.ToString(@"hh\:mm\:ss") : ts.ToString(@"mm\:ss");
    }

    private static Pen CreatePen(Color color, double thickness)
    {
        var brush = CreateBrush(color);
        var pen = new Pen(brush, thickness) { StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round };
        pen.Freeze();
        return pen;
    }

    private static SolidColorBrush CreateBrush(Color color)
    {
        var b = new SolidColorBrush(color);
        b.Freeze();
        return b;
    }
}
