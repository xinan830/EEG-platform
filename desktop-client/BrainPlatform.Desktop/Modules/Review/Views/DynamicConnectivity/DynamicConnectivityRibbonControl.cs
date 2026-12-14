using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.DynamicConnectivity;

public sealed class DynamicConnectivityRibbonControl : FrameworkElement
{
    private static readonly Color[] StatePalette =
    [
        Color.FromRgb(37, 99, 235),
        Color.FromRgb(234, 88, 12),
        Color.FromRgb(22, 163, 74),
        Color.FromRgb(147, 51, 234),
        Color.FromRgb(220, 38, 38),
        Color.FromRgb(13, 148, 136),
        Color.FromRgb(202, 138, 4),
        Color.FromRgb(219, 39, 119),
    ];

    public static readonly DependencyProperty WindowsProperty =
        DependencyProperty.Register(nameof(Windows), typeof(IReadOnlyList<DynamicConnectivityWindowRowDto>),
            typeof(DynamicConnectivityRibbonControl),
            new FrameworkPropertyMetadata(Array.Empty<DynamicConnectivityWindowRowDto>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty CursorSecondsProperty =
        DependencyProperty.Register(nameof(CursorSeconds), typeof(double), typeof(DynamicConnectivityRibbonControl),
            new FrameworkPropertyMetadata(0.0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public IReadOnlyList<DynamicConnectivityWindowRowDto> Windows
    {
        get => (IReadOnlyList<DynamicConnectivityWindowRowDto>)GetValue(WindowsProperty);
        set => SetValue(WindowsProperty, value);
    }

    public double CursorSeconds
    {
        get => (double)GetValue(CursorSecondsProperty);
        set => SetValue(CursorSecondsProperty, value);
    }

    public event EventHandler<(double CenterSeconds, int? StateId)>? WindowSelected;

    public DynamicConnectivityRibbonControl()
    {
        ClipToBounds = true;
        Cursor = Cursors.Hand;
    }

    /// <summary>Display cells meet halfway between centers; backend window times stay unchanged.</summary>
    internal (double StartSeconds, double EndSeconds) GetDisplayInterval(int index)
    {
        var start = index == 0 ? Windows[0].StartSeconds
            : (Windows[index - 1].CenterSeconds + Windows[index].CenterSeconds) * 0.5;
        var end = index == Windows.Count - 1 ? Windows[^1].EndSeconds
            : (Windows[index].CenterSeconds + Windows[index + 1].CenterSeconds) * 0.5;
        return (start, end);
    }

    internal DynamicConnectivityWindowRowDto? HitTestWindow(double absoluteSeconds)
    {
        if (Windows.Count == 0 || !double.IsFinite(absoluteSeconds)) return null;
        for (var i = 0; i < Windows.Count; i++)
        {
            var (start, end) = GetDisplayInterval(i);
            if (absoluteSeconds >= start && (absoluteSeconds < end ||
                (i == Windows.Count - 1 && absoluteSeconds == end)))
                return Windows[i];
        }
        return null;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (Windows.Count == 0 || ActualWidth <= 20) return;
        var tMin = Windows[0].StartSeconds;
        var tMax = Math.Max(tMin + 0.1, Windows[^1].EndSeconds);
        var x = Math.Clamp(e.GetPosition(this).X, 0, ActualWidth);
        var clickedTime = tMin + (x / ActualWidth) * (tMax - tMin);
        if (HitTestWindow(clickedTime) is { } hit)
            WindowSelected?.Invoke(this, (hit.CenterSeconds, hit.Available ? hit.StateId : null));
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 80 || ActualHeight < 36) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        if (Windows.Count == 0)
        {
            var empty = new FormattedText("等待动态连接状态序列…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        const double topPad = 4, bottomPad = 18;
        var bandH = Math.Max(14, ActualHeight - topPad - bottomPad);
        var tMin = Windows[0].StartSeconds;
        var tSpan = Math.Max(0.1, Windows[^1].EndSeconds - tMin);
        var gapBrush = new SolidColorBrush(Color.FromRgb(226, 232, 240));

        for (var i = 0; i < Windows.Count; i++)
        {
            var w = Windows[i];
            var (start, end) = GetDisplayInterval(i);
            var x0 = ((start - tMin) / tSpan) * ActualWidth;
            var x1 = ((end - tMin) / tSpan) * ActualWidth;
            var rect = new Rect(x0, topPad, Math.Max(0.0, x1 - x0), bandH);
            if (!w.Available || w.StateId is not { } sid)
            {
                dc.DrawRectangle(gapBrush, null, rect);
                continue;
            }
            var c = StatePalette[(sid - 1) % StatePalette.Length];
            dc.DrawRectangle(new SolidColorBrush(c), null, rect);
        }

        if (CursorSeconds >= tMin && CursorSeconds <= tMin + tSpan)
        {
            var cx = ((CursorSeconds - tMin) / tSpan) * ActualWidth;
            dc.DrawLine(new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 1.5), new Point(cx, 0), new Point(cx, topPad + bandH));
        }

        var axisBrush = new SolidColorBrush(Color.FromRgb(100, 116, 139));
        var startLbl = new FormattedText($"{tMin:F1}s", CultureInfo.InvariantCulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, axisBrush, dpi);
        var endLbl = new FormattedText($"{tMin + tSpan:F1}s (灰=不可用间隔)", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, axisBrush, dpi);
        dc.DrawText(startLbl, new Point(2, topPad + bandH + 2));
        dc.DrawText(endLbl, new Point(Math.Max(40, ActualWidth - endLbl.Width - 2), topPad + bandH + 2));
    }
}
