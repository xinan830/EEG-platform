using System.Globalization;
using System.Windows;
using System.Windows.Media;

namespace BrainPlatform.Desktop.Modules.Review.Views.Pac;

public sealed class PacPhaseHistogramControl : FrameworkElement
{
    public static readonly DependencyProperty HistogramProperty =
        DependencyProperty.Register(nameof(Histogram), typeof(IReadOnlyList<double>), typeof(PacPhaseHistogramControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public IReadOnlyList<double>? Histogram
    {
        get => (IReadOnlyList<double>?)GetValue(HistogramProperty);
        set => SetValue(HistogramProperty, value);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 100 || ActualHeight < 80) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var hist = Histogram;
        if (hist is null || hist.Count == 0)
        {
            var empty = new FormattedText("无有效峰值相位分布", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 10.5, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        const double padL = 12, padR = 12, padT = 10, padB = 22;
        var rect = new Rect(padL, padT, Math.Max(40, ActualWidth - padL - padR), Math.Max(30, ActualHeight - padT - padB));
        var maxV = Math.Max(1.0 / hist.Count * 1.25, hist.Max());
        var bw = rect.Width / hist.Count;
        var barBrush = new SolidColorBrush(Color.FromRgb(14, 116, 144));
        var uniformY = rect.Bottom - (1.0 / hist.Count / maxV) * rect.Height;

        for (var i = 0; i < hist.Count; i++)
        {
            var h = Math.Clamp(hist[i] / maxV, 0.0, 1.0) * rect.Height;
            dc.DrawRectangle(barBrush, null, new Rect(rect.Left + i * bw + 1, rect.Bottom - h, Math.Max(2, bw - 2), h));
        }

        var dashPen = new Pen(new SolidColorBrush(Color.FromRgb(220, 38, 38)), 1.0) { DashStyle = DashStyles.Dash };
        dc.DrawLine(dashPen, new Point(rect.Left, uniformY), new Point(rect.Right, uniformY));

        var lblBrush = new SolidColorBrush(Color.FromRgb(100, 116, 139));
        var lblL = new FormattedText("-π", CultureInfo.InvariantCulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, lblBrush, dpi);
        var lblC = new FormattedText("0 (相位)", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, lblBrush, dpi);
        var lblR = new FormattedText("+π", CultureInfo.InvariantCulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5, lblBrush, dpi);
        dc.DrawText(lblL, new Point(rect.Left, rect.Bottom + 3));
        dc.DrawText(lblC, new Point(rect.Left + (rect.Width - lblC.Width) / 2, rect.Bottom + 3));
        dc.DrawText(lblR, new Point(rect.Right - lblR.Width, rect.Bottom + 3));
    }
}
