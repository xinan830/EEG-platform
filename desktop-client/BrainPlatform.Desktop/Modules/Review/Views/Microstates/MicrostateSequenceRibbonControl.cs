using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.Microstates;

/// <summary>Millisecond microstate color-ribbon + GFP trace with overview scrubber.</summary>
public sealed class MicrostateSequenceRibbonControl : FrameworkElement
{
    private const double LeftMargin = 46;
    private const double RightMargin = 12;
    private const double TopMargin = 8;
    private const double AxisGap = 20;
    private const double OverviewHeight = 22;
    private const double BottomMargin = 18;

    private bool _isDraggingOverview;
    private double _dragStartX;
    private double _dragStartOffsetMs;
    private Point? _hoverPoint;

    public event Action<double>? TimeClicked;

    public static readonly DependencyProperty SegmentsProperty = DependencyProperty.Register(
        nameof(Segments), typeof(IReadOnlyList<MicrostateSegmentRun>), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ClassesProperty = DependencyProperty.Register(
        nameof(Classes), typeof(IReadOnlyList<MicrostateClassSummary>), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty GfpUvProperty = DependencyProperty.Register(
        nameof(GfpUv), typeof(IReadOnlyList<double>), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty GfpStepMsProperty = DependencyProperty.Register(
        nameof(GfpStepMs), typeof(double), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(4.0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty TotalDurationMsProperty = DependencyProperty.Register(
        nameof(TotalDurationMs), typeof(double), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(60000.0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ViewportOffsetMsProperty = DependencyProperty.Register(
        nameof(ViewportOffsetMs), typeof(double), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(0.0d, FrameworkPropertyMetadataOptions.AffectsRender | FrameworkPropertyMetadataOptions.BindsTwoWayByDefault));

    public static readonly DependencyProperty ViewportDurationMsProperty = DependencyProperty.Register(
        nameof(ViewportDurationMs), typeof(double), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(2000.0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty CursorRelativeMsProperty = DependencyProperty.Register(
        nameof(CursorRelativeMs), typeof(double?), typeof(MicrostateSequenceRibbonControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public IReadOnlyList<MicrostateSegmentRun>? Segments
    {
        get => (IReadOnlyList<MicrostateSegmentRun>?)GetValue(SegmentsProperty);
        set => SetValue(SegmentsProperty, value);
    }

    public IReadOnlyList<MicrostateClassSummary>? Classes
    {
        get => (IReadOnlyList<MicrostateClassSummary>?)GetValue(ClassesProperty);
        set => SetValue(ClassesProperty, value);
    }

    public IReadOnlyList<double>? GfpUv
    {
        get => (IReadOnlyList<double>?)GetValue(GfpUvProperty);
        set => SetValue(GfpUvProperty, value);
    }

    public double GfpStepMs
    {
        get => (double)GetValue(GfpStepMsProperty);
        set => SetValue(GfpStepMsProperty, value);
    }

    public double TotalDurationMs
    {
        get => (double)GetValue(TotalDurationMsProperty);
        set => SetValue(TotalDurationMsProperty, value);
    }

    public double ViewportOffsetMs
    {
        get => (double)GetValue(ViewportOffsetMsProperty);
        set => SetValue(ViewportOffsetMsProperty, value);
    }

    public double ViewportDurationMs
    {
        get => (double)GetValue(ViewportDurationMsProperty);
        set => SetValue(ViewportDurationMsProperty, value);
    }

    public double? CursorRelativeMs
    {
        get => (double?)GetValue(CursorRelativeMsProperty);
        set => SetValue(CursorRelativeMsProperty, value);
    }

    public MicrostateSequenceRibbonControl()
    {
        ClipToBounds = true;
        MouseMove += OnMouseMove;
        MouseLeave += (_, _) => { _hoverPoint = null; InvalidateVisual(); };
        MouseLeftButtonDown += OnMouseLeftDown;
        MouseLeftButtonUp += OnMouseLeftUp;
        MouseWheel += OnMouseWheel;
    }

    private (Rect MainRect, Rect OverviewRect) ComputeRects()
    {
        var w = Math.Max(40, ActualWidth - LeftMargin - RightMargin);
        var mainH = Math.Max(48, ActualHeight - TopMargin - AxisGap - OverviewHeight - BottomMargin);
        return (
            new Rect(LeftMargin, TopMargin, w, mainH),
            new Rect(LeftMargin, TopMargin + mainH + AxisGap, w, OverviewHeight)
        );
    }

    private (double StartMs, double EndMs, double TotalMs) EffectiveWindow()
    {
        var total = Math.Max(100.0, TotalDurationMs);
        var span = Math.Clamp(ViewportDurationMs, 200.0, total);
        var start = Math.Clamp(ViewportOffsetMs, 0.0, Math.Max(0.0, total - span));
        return (start, start + span, total);
    }

    private void OnMouseLeftDown(object sender, MouseButtonEventArgs e)
    {
        var pos = e.GetPosition(this);
        var (mainRect, overRect) = ComputeRects();
        if (overRect.Contains(pos))
        {
            _isDraggingOverview = true;
            _dragStartX = pos.X;
            var (startMs, _, totalMs) = EffectiveWindow();
            var clickMs = ((pos.X - overRect.X) / Math.Max(1.0, overRect.Width)) * totalMs;
            var span = Math.Clamp(ViewportDurationMs, 200.0, totalMs);
            if (clickMs < startMs || clickMs > startMs + span)
                ViewportOffsetMs = Math.Clamp(clickMs - span * 0.5, 0.0, Math.Max(0.0, totalMs - span));
            _dragStartOffsetMs = ViewportOffsetMs;
            CaptureMouse();
            e.Handled = true;
            return;
        }

        if (mainRect.Contains(pos))
        {
            var (startMs, endMs, _) = EffectiveWindow();
            var ratio = (pos.X - mainRect.X) / Math.Max(1.0, mainRect.Width);
            TimeClicked?.Invoke(startMs + ratio * (endMs - startMs));
        }
    }

    private void OnMouseLeftUp(object sender, MouseButtonEventArgs e)
    {
        if (!_isDraggingOverview) return;
        _isDraggingOverview = false;
        ReleaseMouseCapture();
    }

    private void OnMouseMove(object sender, MouseEventArgs e)
    {
        var pos = e.GetPosition(this);
        if (_isDraggingOverview)
        {
            var (_, overRect) = ComputeRects();
            var total = Math.Max(100.0, TotalDurationMs);
            var span = Math.Clamp(ViewportDurationMs, 200.0, total);
            var deltaMs = ((pos.X - _dragStartX) / Math.Max(1.0, overRect.Width)) * total;
            ViewportOffsetMs = Math.Clamp(_dragStartOffsetMs + deltaMs, 0.0, Math.Max(0.0, total - span));
            return;
        }
        _hoverPoint = pos;
        InvalidateVisual();
    }

    private void OnMouseWheel(object sender, MouseWheelEventArgs e)
    {
        var total = Math.Max(100.0, TotalDurationMs);
        var span = Math.Clamp(ViewportDurationMs, 200.0, total);
        var step = span * 0.25 * (e.Delta > 0 ? -1 : 1);
        ViewportOffsetMs = Math.Clamp(ViewportOffsetMs + step, 0.0, Math.Max(0.0, total - span));
        e.Handled = true;
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 120 || ActualHeight < 120) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var (mainRect, overRect) = ComputeRects();
        var (winStart, winEnd, totalMs) = EffectiveWindow();
        var winSpan = Math.Max(1.0, winEnd - winStart);

        var bg = Brush("#F8FAFC");
        var border = Pen("#CBD5E1", 1.0);
        dc.DrawRectangle(bg, border, mainRect);
        dc.DrawRectangle(bg, border, overRect);

        var segments = Segments;
        var classes = Classes;
        if (segments is null || segments.Count == 0)
        {
            DrawText(dc, "运行微状态聚类后展示毫秒级序列带与 GFP 曲线", mainRect.X + 12, mainRect.Y + mainRect.Height / 2 - 8, 11.5, "#64748B", dpi);
            return;
        }

        // 1. Main RLE Ribbon
        dc.PushClip(new RectangleGeometry(mainRect));
        foreach (var seg in segments)
        {
            if (seg.EndMs <= winStart) continue;
            if (seg.StartMs >= winEnd) break;
            var s = Math.Max(winStart, seg.StartMs);
            var e = Math.Min(winEnd, seg.EndMs);
            var x1 = mainRect.X + (s - winStart) / winSpan * mainRect.Width;
            var x2 = mainRect.X + (e - winStart) / winSpan * mainRect.Width;
            var color = seg.State >= 0
                ? MicrostatePalette.GetStateColor(seg.State, classes is not null && seg.State < classes.Count ? classes[seg.State].ColorHex : null)
                : Color.FromRgb(226, 232, 240);
            color.A = seg.State >= 0 ? (byte)215 : (byte)255;
            dc.DrawRectangle(new SolidColorBrush(color), null, new Rect(x1, mainRect.Y + 1, Math.Max(1.0, x2 - x1), mainRect.Height - 2));
        }

        // 2. GFP Curve
        DrawGfpTrace(dc, mainRect, winStart, winEnd);

        // 3. Playback Cursor
        if (CursorRelativeMs is { } cursorMs && cursorMs >= winStart && cursorMs <= winEnd)
        {
            var cx = mainRect.X + (cursorMs - winStart) / winSpan * mainRect.Width;
            dc.DrawLine(Pen("#0F172A", 1.6), new Point(cx, mainRect.Y), new Point(cx, mainRect.Bottom));
        }
        dc.Pop();

        // 4. Axes & Ticks
        DrawText(dc, "GFP (µV)", 4, mainRect.Y + mainRect.Height / 2 - 7, 10, "#475569", dpi);
        const int tickCount = 5;
        for (var i = 0; i <= tickCount; i++)
        {
            var tMs = winStart + winSpan * i / tickCount;
            var x = mainRect.X + mainRect.Width * i / tickCount;
            dc.DrawLine(Pen("#94A3B8", 1.0), new Point(x, mainRect.Bottom), new Point(x, mainRect.Bottom + 3));
            DrawText(dc, $"{tMs:F0} ms", Math.Min(x - 16, mainRect.Right - 38), mainRect.Bottom + 4, 9.5, "#64748B", dpi);
        }

        // 5. Overview Bar + Viewport Selection Window
        dc.PushClip(new RectangleGeometry(overRect));
        var overStep = Math.Max(1, segments.Count / 600);
        for (var i = 0; i < segments.Count; i += overStep)
        {
            var seg = segments[i];
            var x1 = overRect.X + (seg.StartMs / totalMs) * overRect.Width;
            var x2 = overRect.X + (seg.EndMs / totalMs) * overRect.Width;
            var c = seg.State >= 0
                ? MicrostatePalette.GetStateColor(seg.State, classes is not null && seg.State < classes.Count ? classes[seg.State].ColorHex : null)
                : Color.FromRgb(203, 213, 225);
            dc.DrawRectangle(new SolidColorBrush(c), null, new Rect(x1, overRect.Y + 2, Math.Max(1.0, x2 - x1), overRect.Height - 4));
        }
        var vx1 = overRect.X + (winStart / totalMs) * overRect.Width;
        var vw = Math.Max(10.0, (winSpan / totalMs) * overRect.Width);
        dc.DrawRectangle(new SolidColorBrush(Color.FromArgb(65, 255, 255, 255)), Pen("#0F172A", 1.5),
            new Rect(vx1, overRect.Y, Math.Min(vw, overRect.Right - vx1), overRect.Height));
        dc.Pop();

        DrawText(dc, "0 s", overRect.X, overRect.Bottom + 2, 9.5, "#64748B", dpi);
        DrawText(dc, $"{totalMs / 1000.0:F0} s", overRect.Right - 28, overRect.Bottom + 2, 9.5, "#64748B", dpi);

        // 6. Hover Tooltip
        if (_hoverPoint is { } hp && mainRect.Contains(hp))
            DrawHoverBadge(dc, mainRect, hp, winStart, winSpan, dpi);
    }

    private void DrawGfpTrace(DrawingContext dc, Rect rect, double winStart, double winEnd)
    {
        var gfp = GfpUv;
        var stepMs = Math.Max(0.5, GfpStepMs);
        if (gfp is null || gfp.Count < 2) return;

        var startIdx = Math.Max(0, (int)Math.Floor(winStart / stepMs));
        var endIdx = Math.Min(gfp.Count - 1, (int)Math.Ceiling(winEnd / stepMs));
        if (endIdx <= startIdx) return;

        var maxGfp = 1.0;
        for (var i = startIdx; i <= endIdx; i++)
        {
            if (double.IsFinite(gfp[i]) && gfp[i] > maxGfp) maxGfp = gfp[i];
        }

        var winSpan = Math.Max(1.0, winEnd - winStart);
        var stride = Math.Max(1, (endIdx - startIdx) / Math.Max(200, (int)rect.Width * 2));
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            var started = false;
            for (var i = startIdx; i <= endIdx; i += stride)
            {
                var x = rect.X + (i * stepMs - winStart) / winSpan * rect.Width;
                var y = rect.Bottom - 6 - Math.Clamp(gfp[i] / maxGfp, 0.0, 1.0) * (rect.Height - 14);
                var pt = new Point(x, y);
                if (!started) { ctx.BeginFigure(pt, false, false); started = true; }
                else ctx.LineTo(pt, true, false);
            }
        }
        geo.Freeze();
        dc.DrawGeometry(null, Pen("#0F172A", 1.5), geo);
    }

    private void DrawHoverBadge(DrawingContext dc, Rect rect, Point hp, double winStart, double winSpan, double dpi)
    {
        var tMs = winStart + (hp.X - rect.X) / Math.Max(1.0, rect.Width) * winSpan;
        var seg = Segments?.FirstOrDefault(s => tMs >= s.StartMs && tMs <= s.EndMs);
        var stateText = seg is { State: >= 0 } && Classes is not null && seg.State < Classes.Count
            ? $"状态 {Classes[seg.State].Label} ({seg.EndMs - seg.StartMs:F0} ms)"
            : "坏段/未标注";
        var idx = GfpUv is not null ? Math.Clamp((int)Math.Round(tMs / Math.Max(0.5, GfpStepMs)), 0, Math.Max(0, GfpUv.Count - 1)) : -1;
        var gfpText = idx >= 0 && GfpUv is not null && GfpUv.Count > 0 ? $" · GFP {GfpUv[idx]:F1} µV" : string.Empty;
        var label = $"{tMs:F0} ms · {stateText}{gfpText}";
        var ft = new FormattedText(label, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), 10.5, Brush("#0F172A"), dpi);
        var boxX = Math.Clamp(hp.X + 8, rect.X + 4, rect.Right - ft.Width - 16);
        var box = new Rect(boxX, rect.Y + 4, ft.Width + 12, ft.Height + 6);
        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(235, 255, 255, 255)), Pen("#94A3B8", 1.0), box, 4, 4);
        dc.DrawText(ft, new Point(box.X + 6, box.Y + 3));
    }

    private static Brush Brush(string hex) => new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
    private static Pen Pen(string hex, double thickness) => new(Brush(hex), thickness);

    private static void DrawText(DrawingContext dc, string text, double x, double y, double size, string colorHex, double dpi)
    {
        var ft = new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), size, Brush(colorHex), dpi);
        dc.DrawText(ft, new Point(x, y));
    }
}
