using System.Globalization;
using System.Windows;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.DynamicConnectivity;

public sealed class DynamicConnectivityMatrixControl : FrameworkElement
{
    public static readonly DependencyProperty StateProperty =
        DependencyProperty.Register(nameof(State), typeof(DynamicConnectivityStateSummaryDto),
            typeof(DynamicConnectivityMatrixControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ChannelsProperty =
        DependencyProperty.Register(nameof(Channels), typeof(IReadOnlyList<string>),
            typeof(DynamicConnectivityMatrixControl),
            new FrameworkPropertyMetadata(Array.Empty<string>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public DynamicConnectivityStateSummaryDto? State
    {
        get => (DynamicConnectivityStateSummaryDto?)GetValue(StateProperty);
        set => SetValue(StateProperty, value);
    }

    public IReadOnlyList<string> Channels
    {
        get => (IReadOnlyList<string>)GetValue(ChannelsProperty);
        set => SetValue(ChannelsProperty, value);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 100 || ActualHeight < 100) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        if (State is null || Channels.Count == 0 || State.MeanMatrix.Count != Channels.Count)
        {
            var empty = new FormattedText("等待状态平均矩阵…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        const double marginL = 38, marginB = 26, marginT = 8, marginR = 64;
        var side = Math.Max(40, Math.Min(ActualWidth - marginL - marginR, ActualHeight - marginT - marginB));
        var rect = new Rect(marginL, marginT, side, side);
        var n = Channels.Count;
        var cell = side / n;
        var borderPen = new Pen(new SolidColorBrush(Color.FromArgb(40, 255, 255, 255)), 0.5);

        for (var r = 0; r < n; r++)
        {
            for (var c = 0; c < n; c++)
            {
                var v = State.MeanMatrix[r][c];
                var color = r == c ? Color.FromRgb(241, 245, 249) : MapHeat(v);
                dc.DrawRectangle(new SolidColorBrush(color), borderPen, new Rect(rect.Left + c * cell, rect.Top + r * cell, cell, cell));
            }
        }

        var step = n > 12 ? 2 : 1;
        var axisBrush = new SolidColorBrush(Color.FromRgb(71, 85, 105));
        for (var i = 0; i < n; i += step)
        {
            var lbl = new FormattedText(Channels[i], CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 8.5, axisBrush, dpi);
            dc.DrawText(lbl, new Point(rect.Left - lbl.Width - 3, rect.Top + (i + 0.5) * cell - lbl.Height / 2));
            dc.DrawText(lbl, new Point(rect.Left + (i + 0.5) * cell - lbl.Width / 2, rect.Bottom + 3));
        }

        // One absolute scale across every state; equal colors mean equal weights.
        var legend = new Rect(rect.Right + 12, rect.Top, 12, side);
        var gradient = new LinearGradientBrush(MapHeat(0), MapHeat(1), new Point(0, 1), new Point(0, 0));
        dc.DrawRectangle(gradient, null, legend);
        foreach (var value in new[] { 0.0, 0.5, 1.0 })
        {
            var label = new FormattedText(value.ToString("F1", CultureInfo.InvariantCulture),
                CultureInfo.InvariantCulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9, axisBrush, dpi);
            dc.DrawText(label, new Point(legend.Right + 4,
                Math.Clamp(legend.Bottom - value * side - label.Height / 2, legend.Top, legend.Bottom - label.Height)));
        }
    }

    internal static Color MapHeat(double t)
    {
        t = Math.Clamp(t, 0.0, 1.0);
        return Color.FromRgb(
            (byte)Math.Round(30 + (220 - 30) * t),
            (byte)Math.Round(58 + (38 - 58) * t),
            (byte)Math.Round(138 + (38 - 138) * t));
    }
}
