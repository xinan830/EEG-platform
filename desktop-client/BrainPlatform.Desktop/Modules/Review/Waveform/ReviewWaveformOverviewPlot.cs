using System.Globalization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrainPlatform.Desktop.Modules.Review.Waveform;

internal sealed class ReviewWaveformOverviewPlot : FrameworkElement
{
    internal const double DefaultLabelWidth = 76;
    private const double MinLabelWidth = 58;
    private const double MaxLabelWidth = 104;
    private const double RightMargin = 12;

    private static readonly Typeface LabelTypeface = new("Segoe UI");
    private static readonly Typeface MonoTypeface = new("Consolas, Segoe UI");
    private static readonly Brush EvenRowBrush = Freeze(new SolidColorBrush(Colors.White));
    private static readonly Brush OddRowBrush = Freeze(new SolidColorBrush(Color.FromRgb(0xF8, 0xFA, 0xFC)));
    private static readonly Brush ChannelTextBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x33, 0x41, 0x55)));
    private static readonly Brush ScaleTextBrush = Freeze(new SolidColorBrush(Color.FromRgb(0x94, 0xA3, 0xB8)));
    private static readonly Pen TracePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0x25, 0x63, 0xEB))), 1.0));
    private static readonly Pen RowLinePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0xEE, 0xF2, 0xF6))), 1.0));
    private static readonly Pen GridPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0))), 1.0));
    private static readonly Pen HeaderDividerPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0))), 1.0));
    private static readonly Brush ViewportBandBrush = Freeze(new SolidColorBrush(Color.FromArgb(0x12, 0x0F, 0x17, 0x2A)));
    private static readonly Pen PlayheadPen = Freeze(CreateDashedPen(Color.FromRgb(0x0F, 0x17, 0x2A), 1.35, [4, 3]));
    private static readonly Brush HoverRowBrush = Freeze(new SolidColorBrush(Color.FromArgb(0x10, 0x25, 0x63, 0xEB)));
    private static readonly Pen HoverLinePen = Freeze(CreateDashedPen(Color.FromRgb(0x64, 0x74, 0x8B), 1.0, [4, 3]));
    private static readonly Pen DragLinePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(0xDC, 0x26, 0x26))), 1.5));
    private static readonly Brush TooltipBgBrush = Freeze(new SolidColorBrush(Color.FromArgb(0xEC, 0x0F, 0x17, 0x2A)));
    private static readonly Brush TooltipTextBrush = Freeze(new SolidColorBrush(Colors.White));

    private readonly ReviewDisplayFrame frame;
    private readonly IReadOnlyList<string> labels;
    private readonly string[] displayNames;
    private readonly double[] peakVolts;
    private readonly string[] scaleLabels;
    private readonly Func<double, string> formatTime;

    private double viewStartSeconds;
    private double viewEndSeconds;
    private double rowHeightPixels = 30;
    private double labelWidth = DefaultLabelWidth;
    private Rect plotArea = Rect.Empty;
    private Size cachedSize = Size.Empty;
    private double cachedDpi = 1;
    private ImageSource? cachedStaticLayer;
    private double? viewportStartSeconds;
    private double? viewportEndSeconds;
    private double? currentPositionSeconds;
    private double? hoverSeconds;
    private int hoverRowIndex = -1;
    private double? dragSeconds;
    private double? lastReportedHover;

    public event EventHandler<double>? PositionCommitted;
    public event EventHandler<(double Left, double Width)>? PlotBoundsChanged;
    public event EventHandler<double?>? HoverSecondsChanged;
    public event EventHandler<(double Delta, double AnchorSeconds)>? ZoomRequested;
    public event EventHandler<double>? PanRequested;

    public double PlotLeft => plotArea.Left;
    public double PlotWidth => plotArea.Width;

    public ReviewWaveformOverviewPlot(ReviewDisplayFrame frame, IReadOnlyList<string> labels, Func<double, string> formatTime)
    {
        this.frame = frame;
        this.labels = labels;
        this.formatTime = formatTime;
        viewStartSeconds = frame.WindowStartSeconds;
        viewEndSeconds = frame.WindowEndSeconds;

        var count = frame.Traces.Count;
        displayNames = new string[count];
        peakVolts = new double[count];
        scaleLabels = new string[count];
        for (var i = 0; i < count; i++)
        {
            displayNames[i] = labels.ElementAtOrDefault(i) ?? frame.OutputChannelNames[i];
            var peak = 0d;
            foreach (var v in frame.Traces[i].ValuesVolts)
                if (double.IsFinite(v) && Math.Abs(v) > peak) peak = Math.Abs(v);
            peakVolts[i] = peak;
            scaleLabels[i] = peak > 0 ? $"±{peak * 1e6:0} µV" : "无信号";
        }

        MinHeight = count * rowHeightPixels;
        Cursor = Cursors.Hand;
        SnapsToDevicePixels = true;
        AutomationProperties.SetName(this, "全段波形预览");
    }

    public void SetViewRange(double startSeconds, double endSeconds)
    {
        if (Math.Abs(viewStartSeconds - startSeconds) < 1e-9 && Math.Abs(viewEndSeconds - endSeconds) < 1e-9) return;
        viewStartSeconds = startSeconds;
        viewEndSeconds = endSeconds;
        cachedStaticLayer = null;
        InvalidateVisual();
    }

    public void SetRowHeight(double rowHeight)
    {
        var clamped = Math.Clamp(rowHeight, 24, 64);
        if (Math.Abs(rowHeightPixels - clamped) < 0.1) return;
        rowHeightPixels = clamped;
        MinHeight = frame.Traces.Count * rowHeightPixels;
        cachedStaticLayer = null;
        InvalidateMeasure();
        InvalidateVisual();
    }

    public void UpdateNavigationState(double? viewportStart, double? viewportEnd, double? currentPosition)
    {
        viewportStartSeconds = viewportStart;
        viewportEndSeconds = viewportEnd;
        currentPositionSeconds = currentPosition;
        InvalidateVisual();
    }

    public bool TryGetSeconds(Point position, out double seconds)
    {
        seconds = 0;
        if (!plotArea.Contains(position) || plotArea.Width <= 0) return false;
        var fraction = (position.X - plotArea.Left) / plotArea.Width;
        seconds = viewStartSeconds + fraction * (viewEndSeconds - viewStartSeconds);
        return true;
    }

    protected override void OnPreviewMouseWheel(MouseWheelEventArgs e)
    {
        if ((Keyboard.Modifiers & ModifierKeys.Control) != 0)
        {
            var point = e.GetPosition(this);
            var anchor = TryGetSeconds(point, out var s) ? s : (viewStartSeconds + viewEndSeconds) / 2;
            ZoomRequested?.Invoke(this, (e.Delta, anchor));
            e.Handled = true;
            return;
        }
        if ((Keyboard.Modifiers & ModifierKeys.Shift) != 0)
        {
            PanRequested?.Invoke(this, e.Delta);
            e.Handled = true;
            return;
        }
        base.OnPreviewMouseWheel(e);
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        if (!TryGetSeconds(e.GetPosition(this), out var seconds) || !CaptureMouse()) return;
        dragSeconds = seconds;
        hoverRowIndex = GetRowIndex(e.GetPosition(this).Y);
        ReportHover(seconds);
        InvalidateVisual();
        e.Handled = true;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        if (plotArea.IsEmpty) return;
        var point = e.GetPosition(this);
        hoverRowIndex = GetRowIndex(point.Y);
        if (dragSeconds is not null)
        {
            var clampedX = Math.Clamp(point.X, plotArea.Left, plotArea.Right);
            if (TryGetSeconds(new Point(clampedX, plotArea.Top), out var seconds))
            {
                dragSeconds = seconds;
                ReportHover(seconds);
            }
            InvalidateVisual();
            return;
        }
        if (TryGetSeconds(point, out var hover))
        {
            hoverSeconds = hover;
            ReportHover(hover);
        }
        else
        {
            hoverSeconds = null;
            hoverRowIndex = -1;
            ReportHover(null);
        }
        InvalidateVisual();
    }

    protected override void OnMouseLeave(MouseEventArgs e)
    {
        if (dragSeconds is not null) return;
        hoverSeconds = null;
        hoverRowIndex = -1;
        ReportHover(null);
        InvalidateVisual();
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        if (dragSeconds is not { } seconds) return;
        if (!plotArea.IsEmpty)
        {
            var x = Math.Clamp(e.GetPosition(this).X, plotArea.Left, plotArea.Right);
            if (TryGetSeconds(new Point(x, plotArea.Top), out var final)) seconds = final;
        }
        dragSeconds = null;
        ReleaseMouseCapture();
        e.Handled = true;
        PositionCommitted?.Invoke(this, seconds);
    }

    protected override void OnLostMouseCapture(MouseEventArgs e)
    {
        dragSeconds = null;
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext context)
    {
        base.OnRender(context);
        if (frame.Traces.Count == 0 || ActualHeight <= 10)
        {
            plotArea = Rect.Empty;
            return;
        }

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var nextLabelWidth = ComputeLabelWidth(dpi);
        if (ActualWidth <= nextLabelWidth + RightMargin + 20)
        {
            plotArea = Rect.Empty;
            return;
        }

        var area = new Rect(nextLabelWidth, 0, ActualWidth - nextLabelWidth - RightMargin, ActualHeight);
        if (cachedStaticLayer is null || area != plotArea || cachedSize != RenderSize || Math.Abs(cachedDpi - dpi) > 0.01)
        {
            labelWidth = nextLabelWidth;
            plotArea = area;
            cachedSize = RenderSize;
            cachedDpi = dpi;
            cachedStaticLayer = BuildStaticLayer(dpi);
            PlotBoundsChanged?.Invoke(this, (plotArea.Left, plotArea.Width));
        }

        if (cachedStaticLayer is BitmapSource)
            RenderOptions.SetBitmapScalingMode(this, BitmapScalingMode.NearestNeighbor);
        if (cachedStaticLayer is not null)
            context.DrawImage(cachedStaticLayer, new Rect(0, 0, ActualWidth, ActualHeight));

        DrawDynamicOverlay(context, dpi);
    }

    private double ComputeLabelWidth(double dpi)
    {
        var maxWidth = 0d;
        for (var i = 0; i < displayNames.Length; i++)
        {
            var name = new FormattedText(displayNames[i], CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight, LabelTypeface, 11, ChannelTextBrush, dpi);
            var scale = new FormattedText(scaleLabels[i], CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight, MonoTypeface, 9, ScaleTextBrush, dpi);
            maxWidth = Math.Max(maxWidth, Math.Max(name.Width, scale.Width));
        }
        return Math.Clamp(Math.Ceiling(maxWidth) + 14, MinLabelWidth, MaxLabelWidth);
    }

    private ImageSource BuildStaticLayer(double dpi)
    {
        var visual = new DrawingVisual();
        using (var dc = visual.RenderOpen())
            DrawWaveforms(dc, dpi);

        var pixelWidth = (int)Math.Ceiling(ActualWidth * dpi);
        var pixelHeight = (int)Math.Ceiling(ActualHeight * dpi);
        if (pixelWidth > 0 && pixelHeight > 0 && pixelWidth <= 8192 && pixelHeight <= 8192)
        {
            try
            {
                var bitmap = new RenderTargetBitmap(pixelWidth, pixelHeight, dpi * 96, dpi * 96, PixelFormats.Pbgra32);
                bitmap.Render(visual);
                bitmap.Freeze();
                return bitmap;
            }
            catch (ArgumentException) { }
        }
        var drawing = visual.Drawing;
        if (drawing is not null && drawing.CanFreeze) drawing.Freeze();
        return new DrawingImage(drawing);
    }

    private void DrawWaveforms(DrawingContext context, double dpi)
    {
        var rowHeight = plotArea.Height / frame.Traces.Count;
        var span = viewEndSeconds - viewStartSeconds;

        for (var i = 0; i < frame.Traces.Count; i++)
        {
            var top = i * rowHeight;
            context.DrawRectangle(i % 2 == 0 ? EvenRowBrush : OddRowBrush, null, new Rect(0, top, ActualWidth, rowHeight));
            context.DrawLine(RowLinePen, new Point(0, top + rowHeight), new Point(ActualWidth, top + rowHeight));
        }

        foreach (var tick in ReviewWaveformOverviewRuler.ComputeNiceTicks(viewStartSeconds, viewEndSeconds))
        {
            var x = plotArea.Left + (tick - viewStartSeconds) / span * plotArea.Width;
            context.DrawLine(GridPen, new Point(x, 0), new Point(x, plotArea.Bottom));
        }

        context.DrawLine(HeaderDividerPen, new Point(labelWidth - 0.5, 0), new Point(labelWidth - 0.5, ActualHeight));
        for (var i = 0; i < frame.Traces.Count; i++)
        {
            var center = (i + 0.5) * rowHeight;
            var nameText = new FormattedText(displayNames[i], CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight, LabelTypeface, 11, ChannelTextBrush, dpi)
            {
                MaxTextWidth = labelWidth - 10,
                Trimming = TextTrimming.CharacterEllipsis,
            };
            var scaleText = new FormattedText(scaleLabels[i], CultureInfo.CurrentCulture,
                FlowDirection.LeftToRight, MonoTypeface, 9, ScaleTextBrush, dpi);
            context.DrawText(nameText, new Point(6, center - (nameText.Height + scaleText.Height) / 2 + 1));
            context.DrawText(scaleText, new Point(6, center + (nameText.Height - scaleText.Height) / 2));

            context.PushClip(new RectangleGeometry(new Rect(plotArea.Left, i * rowHeight, plotArea.Width, rowHeight)));
            DrawTrace(context, frame.Traces[i], peakVolts[i], center, rowHeight);
            context.Pop();
        }
    }

    private void DrawTrace(DrawingContext context, ReviewDisplayTracePoints trace, double peak, double center, double rowHeight)
    {
        var span = viewEndSeconds - viewStartSeconds;
        var xs = trace.XSeconds;
        var ys = trace.ValuesVolts;
        var geometry = new StreamGeometry();
        using (var path = geometry.Open())
        {
            var hasPrevious = false;
            for (var i = 0; i < xs.Count; i++)
            {
                var xSec = xs[i];
                if (i + 1 < xs.Count && xs[i + 1] < viewStartSeconds) continue;
                if (i > 0 && xs[i - 1] > viewEndSeconds) break;

                var value = ys[i];
                if (!double.IsFinite(value))
                {
                    hasPrevious = false;
                    continue;
                }
                var fraction = (xSec - viewStartSeconds) / span;
                var y = peak > 0 ? center - value / peak * rowHeight * 0.42 : center;
                var point = new Point(plotArea.Left + fraction * plotArea.Width, y);
                if (hasPrevious) path.LineTo(point, true, false);
                else path.BeginFigure(point, false, false);
                hasPrevious = true;
            }
        }
        geometry.Freeze();
        context.DrawGeometry(null, TracePen, geometry);
    }

    private void DrawDynamicOverlay(DrawingContext context, double dpi)
    {
        var span = viewEndSeconds - viewStartSeconds;
        if (span <= 0) return;

        if (hoverRowIndex >= 0 && hoverRowIndex < frame.Traces.Count)
        {
            var rowHeight = plotArea.Height / frame.Traces.Count;
            context.DrawRectangle(HoverRowBrush, null, new Rect(0, hoverRowIndex * rowHeight, ActualWidth, rowHeight));
        }

        if (viewportStartSeconds is { } vs && viewportEndSeconds is { } ve && ve > vs &&
            ve >= viewStartSeconds && vs <= viewEndSeconds)
        {
            var x1 = plotArea.Left + Math.Clamp((vs - viewStartSeconds) / span, 0, 1) * plotArea.Width;
            var x2 = plotArea.Left + Math.Clamp((ve - viewStartSeconds) / span, 0, 1) * plotArea.Width;
            context.DrawRectangle(ViewportBandBrush, null, new Rect(x1, 0, Math.Max(2, x2 - x1), plotArea.Bottom));
        }

        if (currentPositionSeconds is { } pos && pos >= viewStartSeconds && pos <= viewEndSeconds)
        {
            var px = plotArea.Left + (pos - viewStartSeconds) / span * plotArea.Width;
            context.DrawLine(PlayheadPen, new Point(px, 0), new Point(px, plotArea.Bottom));
        }

        var activeSeconds = dragSeconds ?? hoverSeconds;
        if (activeSeconds is not { } s || s < viewStartSeconds || s > viewEndSeconds) return;
        var ax = plotArea.Left + (s - viewStartSeconds) / span * plotArea.Width;
        context.DrawLine(dragSeconds is not null ? DragLinePen : HoverLinePen, new Point(ax, 0), new Point(ax, plotArea.Bottom));

        var chName = hoverRowIndex >= 0 && hoverRowIndex < displayNames.Length ? displayNames[hoverRowIndex] : null;
        var tip = chName is null ? formatTime(s) : $"{formatTime(s)}  ·  {chName}";
        var tipText = new FormattedText(tip, CultureInfo.CurrentCulture,
            FlowDirection.LeftToRight, MonoTypeface, 11, TooltipTextBrush, dpi);
        var boxW = tipText.Width + 14;
        var boxH = tipText.Height + 6;
        var boxX = ax + 8 + boxW > plotArea.Right ? ax - 8 - boxW : ax + 8;
        boxX = Math.Clamp(boxX, plotArea.Left, Math.Max(plotArea.Left, plotArea.Right - boxW));
        var rowH = plotArea.Height / Math.Max(1, frame.Traces.Count);
        var boxY = hoverRowIndex >= 0 ? Math.Clamp(hoverRowIndex * rowH - boxH - 4, 4, Math.Max(4, plotArea.Bottom - boxH - 4)) : 6;
        context.DrawRoundedRectangle(TooltipBgBrush, null, new Rect(boxX, boxY, boxW, boxH), 5, 5);
        context.DrawText(tipText, new Point(boxX + 7, boxY + 3));
    }

    private int GetRowIndex(double y)
    {
        if (frame.Traces.Count == 0 || y < 0 || y >= plotArea.Height) return -1;
        return Math.Clamp((int)(y / (plotArea.Height / frame.Traces.Count)), 0, frame.Traces.Count - 1);
    }

    private void ReportHover(double? seconds)
    {
        if (lastReportedHover == seconds) return;
        lastReportedHover = seconds;
        HoverSecondsChanged?.Invoke(this, seconds);
    }

    private static Pen CreateDashedPen(Color color, double thickness, double[] dashes) =>
        Freeze(new Pen(Freeze(new SolidColorBrush(color)), thickness) { DashStyle = new DashStyle(dashes, 0) });

    private static T Freeze<T>(T freezable) where T : Freezable
    {
        if (freezable.CanFreeze) freezable.Freeze();
        return freezable;
    }
}
