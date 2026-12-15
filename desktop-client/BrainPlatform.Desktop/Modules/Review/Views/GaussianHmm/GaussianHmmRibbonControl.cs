using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.GaussianHmm;

public sealed class GaussianHmmRibbonControl : FrameworkElement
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

    public static readonly DependencyProperty BinsProperty =
        DependencyProperty.Register(nameof(Bins), typeof(IReadOnlyList<GaussianHmmBinRowDto>),
            typeof(GaussianHmmRibbonControl),
            new FrameworkPropertyMetadata(Array.Empty<GaussianHmmBinRowDto>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty CursorSecondsProperty =
        DependencyProperty.Register(nameof(CursorSeconds), typeof(double), typeof(GaussianHmmRibbonControl),
            new FrameworkPropertyMetadata(0.0d, FrameworkPropertyMetadataOptions.AffectsRender));

    public IReadOnlyList<GaussianHmmBinRowDto> Bins
    {
        get => (IReadOnlyList<GaussianHmmBinRowDto>)GetValue(BinsProperty);
        set => SetValue(BinsProperty, value);
    }

    public double CursorSeconds
    {
        get => (double)GetValue(CursorSecondsProperty);
        set => SetValue(CursorSecondsProperty, value);
    }

    public event EventHandler<(double CenterSeconds, int? StateId)>? BinSelected;

    public GaussianHmmRibbonControl()
    {
        ClipToBounds = true;
        Cursor = Cursors.Hand;
    }

    internal GaussianHmmBinRowDto? HitTestBin(double absoluteSeconds)
    {
        if (Bins.Count == 0 || !double.IsFinite(absoluteSeconds)) return null;
        for (var i = 0; i < Bins.Count; i++)
        {
            var b = Bins[i];
            if (absoluteSeconds >= b.StartSeconds && (absoluteSeconds < b.EndSeconds ||
                (i == Bins.Count - 1 && absoluteSeconds == b.EndSeconds)))
                return b;
        }
        return null;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (Bins.Count == 0 || ActualWidth <= 20) return;
        var tMin = Bins[0].StartSeconds;
        var tMax = Math.Max(tMin + 0.1, Bins[^1].EndSeconds);
        var x = Math.Clamp(e.GetPosition(this).X, 0, ActualWidth);
        var clickedTime = tMin + (x / ActualWidth) * (tMax - tMin);
        if (HitTestBin(clickedTime) is { } hit)
            BinSelected?.Invoke(this, (hit.CenterSeconds, hit.Available ? hit.StateId : null));
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 80 || ActualHeight < 36) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        if (Bins.Count == 0)
        {
            var empty = new FormattedText("等待 Gaussian-HMM Viterbi 状态序列…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        const double topPad = 4, bottomPad = 18;
        var bandH = Math.Max(14, ActualHeight - topPad - bottomPad);
        var tMin = Bins[0].StartSeconds;
        var tSpan = Math.Max(0.1, Bins[^1].EndSeconds - tMin);
        var gapBrush = new SolidColorBrush(Color.FromRgb(226, 232, 240));
        var brushes = StatePalette.Select(c => new SolidColorBrush(c)).ToArray();

        foreach (var b in Bins)
        {
            var x0 = ((b.StartSeconds - tMin) / tSpan) * ActualWidth;
            var x1 = ((b.EndSeconds - tMin) / tSpan) * ActualWidth;
            var rect = new Rect(x0, topPad, Math.Max(0.5, x1 - x0), bandH);
            if (!b.Available || b.StateId is not { } sid)
            {
                dc.DrawRectangle(gapBrush, null, rect);
                continue;
            }
            dc.DrawRectangle(brushes[(sid - 1) % brushes.Length], null, rect);
        }

        if (CursorSeconds >= tMin && CursorSeconds <= tMin + tSpan)
        {
            var cx = ((CursorSeconds - tMin) / tSpan) * ActualWidth;
            dc.DrawLine(new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 1.5), new Point(cx, 0), new Point(cx, topPad + bandH));
        }

        var axisBrush = new SolidColorBrush(Color.FromRgb(100, 116, 139));
        var startLbl = new FormattedText($"{tMin:F1}s", CultureInfo.InvariantCulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, axisBrush, dpi);
        var endLbl = new FormattedText($"{tMin + tSpan:F1}s (灰=不可用/过短段间隔)", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, axisBrush, dpi);
        dc.DrawText(startLbl, new Point(2, topPad + bandH + 2));
        dc.DrawText(endLbl, new Point(Math.Max(40, ActualWidth - endLbl.Width - 2), topPad + bandH + 2));
    }
}
