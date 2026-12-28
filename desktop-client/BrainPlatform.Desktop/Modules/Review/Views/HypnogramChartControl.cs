using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>Classic scientific AASM step Hypnogram with overview/zoom modes, wheel zoom, drag pan, and click-to-seek.</summary>
public sealed partial class HypnogramChartControl : FrameworkElement
{
    public static readonly DependencyProperty EpochsProperty =
        DependencyProperty.Register(nameof(Epochs), typeof(IReadOnlyList<SleepStagingEpochDto>), typeof(HypnogramChartControl),
            new FrameworkPropertyMetadata(Array.Empty<SleepStagingEpochDto>(),
                FrameworkPropertyMetadataOptions.AffectsRender, OnEpochsChanged));

    public static readonly DependencyProperty CursorSecondsProperty =
        DependencyProperty.Register(nameof(CursorSeconds), typeof(double), typeof(HypnogramChartControl),
            new FrameworkPropertyMetadata(0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ReviewStartEpochProperty =
        DependencyProperty.Register(nameof(ReviewStartEpoch), typeof(int?), typeof(HypnogramChartControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ReviewEndExclusiveProperty =
        DependencyProperty.Register(nameof(ReviewEndExclusive), typeof(int?), typeof(HypnogramChartControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public event Action<double>? EpochClicked;
    public event Action<bool, double?, string>? ViewportChanged;

    private static readonly (string Stage, string Label)[] Levels =
    {
        ("W", "W"), ("R", "REM"), ("N1", "N1"), ("N2", "N2"), ("N3", "N3"),
    };

    private static readonly Color StepBlue = Color.FromRgb(30, 58, 138);     // Unified deep navy-blue
    private static readonly Color RemRed = Color.FromRgb(220, 38, 38);       // Crimson REM highlight
    private static readonly Color CursorGreen = Color.FromRgb(5, 150, 105);  // EEG-matched green cursor

    private static readonly Pen HorizontalGridPen = CreatePen(Color.FromRgb(238, 242, 246), 1.0);
    private static readonly Pen BaselinePen = CreatePen(Color.FromRgb(203, 213, 225), 1.0);
    private static readonly Pen TransitionPen = CreatePen(Color.FromRgb(184, 196, 212), 0.9);
    private static readonly Pen CursorPen = CreateDashedPen(CursorGreen, 1.5, [4, 3]);
    private static readonly Pen HoverPen = CreateDashedPen(Color.FromRgb(148, 163, 184), 0.9, [3, 3]);
    private static readonly Pen ReviewBoundaryPen = CreateDashedPen(Color.FromRgb(100, 116, 139), 1.0, [4, 3]);

    private static readonly Brush StepBlueBrush = CreateBrush(StepBlue);
    private static readonly Brush RemRedBrush = CreateBrush(RemRed);
    private static readonly Brush LabelSlateBrush = CreateBrush(Color.FromRgb(71, 85, 105));
    private static readonly Brush AxisBrush = CreateBrush(Color.FromRgb(100, 116, 139));
    private static readonly Brush CursorCapBrush = CreateBrush(CursorGreen);
    private static readonly Brush HoverEpochBrush = CreateBrush(Color.FromArgb(14, 100, 116, 139));
    private static readonly Brush OutsideReviewBrush = CreateBrush(Color.FromArgb(18, 100, 116, 139));
    private static readonly Brush ScrollTrackBrush = CreateBrush(Color.FromRgb(241, 245, 249));
    private static readonly Brush ScrollThumbBrush = CreateBrush(Color.FromRgb(148, 163, 184));

    private const double MarginLeft = 42;
    private const double MarginRight = 18;
    private const double MarginTop = 16;
    private const double MarginBottom = 30;
    private const double MinSpanSeconds = 150.0; // Minimum 5 epochs (2.5 min)

    private double viewStartSeconds;
    private double viewEndSeconds;
    private bool isZoomed;
    private double? activeZoomPresetMinutes;

    private double? hoverX;
    private int hoverEpochIndex = -1;
    private Point? dragOrigin;
    private double dragStartViewStart;
    private double dragStartViewEnd;
    private bool hasDragged;

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern uint GetDoubleClickTime();

    public HypnogramChartControl()
    {
        Cursor = Cursors.Hand;
        ClipToBounds = true;
        singleClick.Interval = TimeSpan.FromMilliseconds(GetDoubleClickTime());
        singleClick.Tick += (_, _) =>
        {
            singleClick.Stop();
            EpochClicked?.Invoke(pendingStart);
        };
        Unloaded += (_, _) => CancelPointer();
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

    public int? ReviewStartEpoch
    {
        get => (int?)GetValue(ReviewStartEpochProperty);
        set => SetValue(ReviewStartEpochProperty, value);
    }

    public int? ReviewEndExclusive
    {
        get => (int?)GetValue(ReviewEndExclusiveProperty);
        set => SetValue(ReviewEndExclusiveProperty, value);
    }

    public bool IsZoomed => isZoomed;
    public double? ActiveZoomMinutes => activeZoomPresetMinutes;
    public string ViewRangeText => FormatClock(viewStartSeconds) + " – " + FormatClock(viewEndSeconds);

    private static void OnEpochsChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is HypnogramChartControl chart)
            chart.RefreshViewport(e.OldValue as IReadOnlyList<SleepStagingEpochDto>);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        var width = ActualWidth;
        var height = ActualHeight;
        if (width < 80 || height < 80) return;

        dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, width, height));
        const double plotLeft = MarginLeft;
        var plotRight = width - MarginRight;
        const double plotTop = MarginTop;
        var plotBottom = height - MarginBottom;
        var plotW = plotRight - plotLeft;
        var plotH = plotBottom - plotTop;
        if (plotW <= 10 || plotH <= 10) return;

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var labelFont = new Typeface(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal);
        var axisFont = new Typeface(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, FontWeights.Normal, FontStretches.Normal);
        var rowStep = plotH / (Levels.Length - 1);

        // Clean horizontal guide lines & neutral Y-axis labels (REM accented in crimson)
        for (var i = 0; i < Levels.Length; i++)
        {
            var y = plotTop + i * rowStep;
            dc.DrawLine(HorizontalGridPen, new Point(plotLeft, y), new Point(plotRight, y));
            var brush = i == 1 ? RemRedBrush : LabelSlateBrush;
            var ft = new FormattedText(Levels[i].Label, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                labelFont, 11, brush, dpi);
            dc.DrawText(ft, new Point(plotLeft - ft.Width - 10, y - ft.Height / 2));
        }

        if (Epochs is not { Count: > 0 } epochs)
        {
            dc.DrawLine(BaselinePen, new Point(plotLeft, plotBottom), new Point(plotRight, plotBottom));
            return;
        }

        var totalDuration = TotalDurationSeconds();
        var (vStart, vEnd) = EffectiveRange();
        var vSpan = Math.Max(1.0, vEnd - vStart);
        double TimeToX(double sec) => plotLeft + ((sec - vStart) / vSpan) * plotW;

        dc.PushClip(new RectangleGeometry(new Rect(plotLeft, plotTop - 3, plotW, plotH + 6)));

        // Optional manual review range shading (outside TIB)
        if (ReviewStartEpoch is int rs && ReviewEndExclusive is int re && (rs > 0 || re < epochs.Count))
        {
            var sSec = epochs[Math.Clamp(rs, 0, epochs.Count - 1)].StartSeconds;
            var eSec = epochs[Math.Clamp(re - 1, 0, epochs.Count - 1)].EndSeconds;
            if (sSec > vStart)
            {
                var sx = Math.Min(plotRight, TimeToX(sSec));
                dc.DrawRectangle(OutsideReviewBrush, null, new Rect(plotLeft, plotTop, Math.Max(0, sx - plotLeft), plotH));
                dc.DrawLine(ReviewBoundaryPen, new Point(sx, plotTop), new Point(sx, plotBottom));
            }
            if (eSec < vEnd)
            {
                var ex = Math.Max(plotLeft, TimeToX(eSec));
                dc.DrawRectangle(OutsideReviewBrush, null, new Rect(ex, plotTop, Math.Max(0, plotRight - ex), plotH));
                dc.DrawLine(ReviewBoundaryPen, new Point(ex, plotTop), new Point(ex, plotBottom));
            }
        }

        // Subtle hover highlight (zero rainbow fills)
        if (hoverEpochIndex >= 0 && hoverEpochIndex < epochs.Count)
        {
            var hep = epochs[hoverEpochIndex];
            var hx0 = Math.Max(plotLeft, TimeToX(hep.StartSeconds));
            var hx1 = Math.Min(plotRight, TimeToX(hep.EndSeconds));
            if (hx1 > hx0)
                dc.DrawRectangle(HoverEpochBrush, null, new Rect(hx0, plotTop, hx1 - hx0, plotH));
        }

        // Merge consecutive identical stage strokes strictly for crisp flat-cap drawing (zero data loss)
        var runs = stageRuns;
        // Thin light-gray vertical connectors first so horizontal sleep structure leads visually
        for (var r = 1; r < runs.Count; r++)
        {
            if (runs[r].StartSec >= vEnd) break;
            if (runs[r].StartSec <= vStart || runs[r].StartSec != runs[r - 1].EndSec) continue;
            var tx = TimeToX(runs[r].StartSec);
            var prevY = plotTop + runs[r - 1].Level * rowStep;
            var currY = plotTop + runs[r].Level * rowStep;
            dc.DrawLine(TransitionPen, new Point(tx, prevY), new Point(tx, currY));
        }

        // Unified deep navy-blue step curve; REM highlighted exclusively as bold crimson horizontal bar
        foreach (var (sSec, eSec, lvl) in runs)
        {
            if (sSec >= vEnd) break;
            if (eSec <= vStart) continue;
            var x0 = Math.Max(plotLeft, TimeToX(sSec));
            var x1 = Math.Min(plotRight, TimeToX(eSec));
            var y = plotTop + lvl * rowStep;
            var isRem = lvl == 1;
            var barH = isRem ? 5.2 : 2.6;
            dc.DrawRectangle(isRem ? RemRedBrush : StepBlueBrush, null,
                new Rect(x0, y - barH / 2.0, Math.Max(1.0, x1 - x0), barH));
        }

        if (hoverX is double hx && hx >= plotLeft && hx <= plotRight)
            dc.DrawLine(HoverPen, new Point(hx, plotTop), new Point(hx, plotBottom));

        dc.Pop();

        // Keep the horizontal N3 trace separate from the time axis.
        plotBottom += 3;

        // Green dashed playback cursor (matches EEG waveform cursor)
        if (CursorSeconds >= vStart && CursorSeconds <= vEnd)
        {
            var cx = TimeToX(CursorSeconds);
            dc.DrawLine(CursorPen, new Point(cx, plotTop), new Point(cx, plotBottom - 3));
            var cap = new StreamGeometry();
            using (var ctx = cap.Open())
            {
                ctx.BeginFigure(new Point(cx - 4.0, plotTop - 6), true, true);
                ctx.LineTo(new Point(cx + 4.0, plotTop - 6), true, false);
                ctx.LineTo(new Point(cx, plotTop), true, false);
            }
            cap.Freeze();
            dc.DrawGeometry(CursorCapBrush, null, cap);
        }

        // Smart round HH:mm:ss time ticks based on visible span
        var labelWidth = new FormattedText("00:00:00", CultureInfo.InvariantCulture,
            FlowDirection.LeftToRight, axisFont, 10, AxisBrush, dpi).Width + 12;
        var tickStep = ChooseTickStepSeconds(vSpan);
        while (plotW * tickStep / vSpan < labelWidth) tickStep *= 2;
        if (plotW >= labelWidth)
            DrawTick(dc, plotLeft, plotLeft, plotRight, plotBottom, FormatClock(vStart), axisFont, dpi);
        for (var sec = Math.Ceiling(vStart / tickStep) * tickStep; sec < vEnd; sec += tickStep)
        {
            var tx = TimeToX(sec);
            if (Math.Min(tx - plotLeft, plotRight - tx) < labelWidth * 1.5) continue;
            DrawTick(dc, tx, plotLeft, plotRight, plotBottom, FormatClock(sec), axisFont, dpi);
        }
        if (plotW >= labelWidth * 2)
            DrawTick(dc, plotRight, plotLeft, plotRight, plotBottom, FormatClock(vEnd), axisFont, dpi);

        // Sleek overview position thumb when zoomed
        if (isZoomed && totalDuration > 0)
        {
            var trackY = height - 4;
            dc.DrawRoundedRectangle(ScrollTrackBrush, null, new Rect(plotLeft, trackY, plotW, 3), 1.5, 1.5);
            var tx0 = plotLeft + (vStart / totalDuration) * plotW;
            var tx1 = plotLeft + (vEnd / totalDuration) * plotW;
            dc.DrawRoundedRectangle(ScrollThumbBrush, null, new Rect(Math.Min(tx0, plotRight - 14), trackY, Math.Max(14, tx1 - tx0), 3), 1.5, 1.5);
        }
    }

    private static void DrawTick(DrawingContext dc, double tx, double plotLeft, double plotRight,
        double plotBottom, string label, Typeface font, double dpi)
    {
        dc.DrawLine(BaselinePen, new Point(tx, plotBottom), new Point(tx, plotBottom + 4));
        var ft = new FormattedText(label, CultureInfo.InvariantCulture, FlowDirection.LeftToRight, font, 10, AxisBrush, dpi);
        dc.DrawText(ft, new Point(Math.Clamp(tx - ft.Width / 2, plotLeft, plotRight - ft.Width), plotBottom + 5));
    }

    private static int FindEpochIndex(IReadOnlyList<SleepStagingEpochDto> epochs, double seconds)
    {
        int lo = 0, hi = epochs.Count;
        while (lo < hi)
        {
            var mid = lo + (hi - lo) / 2;
            if (seconds < epochs[mid].StartSeconds) hi = mid;
            else if (seconds >= epochs[mid].EndSeconds) lo = mid + 1;
            else return mid;
        }
        return seconds >= epochs[^1].EndSeconds ? epochs.Count - 1 : -1;
    }

    private static double ChooseTickStepSeconds(double visibleSeconds) => visibleSeconds switch
    {
        >= 14400 => 3600, // >= 4h -> 1h
        >= 5400 => 1800,  // >= 90m -> 30m
        >= 1800 => 600,   // >= 30m -> 10m
        >= 600 => 300,    // >= 10m -> 5m
        >= 240 => 60,     // >= 4m -> 1m
        _ => 30,          // < 4m -> 30s
    };

    private static string FormatClock(double seconds)
    {
        var ts = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return $"{(int)ts.TotalHours:00}:{ts.Minutes:00}:{ts.Seconds:00}";
    }

    private static int LevelIndex(string stage) => stage switch
    {
        "W" => 0, "R" => 1, "N1" => 2, "N2" => 3, "N3" => 4, _ => 0,
    };

    private static Pen CreatePen(Color color, double thickness)
    {
        var pen = new Pen(CreateBrush(color), thickness) { StartLineCap = PenLineCap.Flat, EndLineCap = PenLineCap.Flat };
        pen.Freeze();
        return pen;
    }

    private static Pen CreateDashedPen(Color color, double thickness, double[] dashes)
    {
        var pen = new Pen(CreateBrush(color), thickness)
        {
            StartLineCap = PenLineCap.Flat,
            EndLineCap = PenLineCap.Flat,
            DashStyle = new DashStyle(dashes, 0),
        };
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
