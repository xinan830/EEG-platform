using System.Globalization;
using System.Windows;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.Controls;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Modules.Review.Views.GaussianHmm;

public sealed class GaussianHmmPatternControl : FrameworkElement
{
    public static readonly DependencyProperty StateProperty =
        DependencyProperty.Register(nameof(State), typeof(GaussianHmmStateSummaryDto),
            typeof(GaussianHmmPatternControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ChannelsProperty =
        DependencyProperty.Register(nameof(Channels), typeof(IReadOnlyList<string>),
            typeof(GaussianHmmPatternControl),
            new FrameworkPropertyMetadata(Array.Empty<string>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public GaussianHmmStateSummaryDto? State
    {
        get => (GaussianHmmStateSummaryDto?)GetValue(StateProperty);
        set => SetValue(StateProperty, value);
    }

    public IReadOnlyList<string> Channels
    {
        get => (IReadOnlyList<string>)GetValue(ChannelsProperty);
        set => SetValue(ChannelsProperty, value);
    }

    public GaussianHmmPatternControl()
    {
        ClipToBounds = true;
        RenderOptions.SetBitmapScalingMode(this, BitmapScalingMode.HighQuality);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 80 || ActualHeight < 80) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        if (State is null)
        {
            var empty = new FormattedText("等待 Gaussian-HMM 状态发射均值…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        if (State.Topomap.Available && State.Topomap.GridWidth > 1 && State.Topomap.GridHeight > 1)
        {
            RenderTopomap(dc, State.Topomap, dpi);
            return;
        }
        RenderChannelBars(dc, State, Channels, dpi);
    }

    private void RenderTopomap(DrawingContext dc, EnvelopeCapTopomapDto topo, double dpi)
    {
        const double colorbarReserve = 24.0;
        var bounds = ScalpMapRenderer.DrawHead(
            dc, ActualWidth, ActualHeight, verticalOffset: 4, reservedHeight: 16,
            pixelsPerDip: dpi, fill: false, showFrontLabel: false, radiusScale: 0.39, horizontalOffset: -colorbarReserve);
        if (bounds.IsEmpty) return;

        var minV = topo.MinValue;
        var span = Math.Max(1e-9, topo.MaxValue - minV);
        var bmp = TopomapBitmapBuilder.BuildBitmap(
            topo.GridValues, topo.GridWidth, topo.GridHeight, v => HeatColor(Math.Clamp((v - minV) / span, 0.0, 1.0)));
        if (bmp is not null)
            TopomapBitmapBuilder.DrawClippedTopomap(dc, bmp, bounds, topo.GridWidth, topo.GridHeight);

        ScalpMapRenderer.DrawHead(
            dc, ActualWidth, ActualHeight, verticalOffset: 4, reservedHeight: 16,
            pixelsPerDip: dpi, fill: false, showFrontLabel: false, radiusScale: 0.39, horizontalOffset: -colorbarReserve);

        var markerFill = new SolidColorBrush(Color.FromRgb(15, 23, 42));
        var markerPen = new Pen(Brushes.White, 0.9);
        foreach (var pt in topo.Points)
        {
            var pos = ScalpMapRenderer.ToCanvas(pt.X, pt.Y, bounds);
            dc.DrawEllipse(markerFill, markerPen, pos, 2.5, 2.5);
        }

        var barH = Math.Min(bounds.Height * 0.72, 150.0);
        var barX = Math.Min(ActualWidth - 44.0, bounds.Right + 16.0);
        var barRect = new Rect(barX, bounds.Y + bounds.Height * 0.5 - barH * 0.5, 10.0, barH);
        TopomapBitmapBuilder.DrawVerticalColorbar(dc, barRect, minV, topo.MaxValue, HeatColor, dpi, unitLabel: "µV", format: "F2");
    }

    private void RenderChannelBars(DrawingContext dc, GaussianHmmStateSummaryDto state, IReadOnlyList<string> channels, double dpi)
    {
        var count = Math.Min(channels.Count, state.EmissionMeanUv.Count);
        if (count == 0) return;

        var noticeText = string.IsNullOrWhiteSpace(state.Topomap.UnavailableReason)
            ? "地形图不可用，退化为通道发射均值柱状图"
            : state.Topomap.UnavailableReason;
        var notice = new FormattedText(noticeText, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), 9.5, new SolidColorBrush(Color.FromRgb(180, 83, 9)), dpi)
        { MaxTextWidth = Math.Max(40, ActualWidth - 8) };
        dc.DrawText(notice, new Point(4, 2));

        var topY = Math.Min(36, notice.Height + 8);
        var maxUv = Math.Max(1e-9, state.EmissionMeanUv.OfType<double>().DefaultIfEmpty(0).Max());
        var rowH = Math.Max(10, (ActualHeight - topY - 4) / count);
        var barFill = new SolidColorBrush(Color.FromRgb(124, 58, 237));
        var trackFill = new SolidColorBrush(Color.FromRgb(241, 245, 249));
        var textBrush = new SolidColorBrush(Color.FromRgb(30, 41, 59));
        var labelW = 50.0;
        var maxBarW = Math.Max(20, ActualWidth - labelW - 56);

        for (var i = 0; i < count; i++)
        {
            var y = topY + i * rowH;
            var chTxt = new FormattedText(channels[i], CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 9.5, textBrush, dpi);
            dc.DrawText(chTxt, new Point(4, y + Math.Max(0, (rowH - chTxt.Height) * 0.5)));
            if (state.EmissionMeanUv[i] is not { } emission)
            {
                var unavailable = new FormattedText("未参与估计", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                    new Typeface("Segoe UI"), 9, textBrush, dpi);
                dc.DrawText(unavailable, new Point(labelW, y + Math.Max(0, (rowH - unavailable.Height) * 0.5)));
                continue;
            }
            var barH = Math.Max(5, rowH - 6);
            var barY = y + (rowH - barH) * 0.5;
            dc.DrawRoundedRectangle(trackFill, null, new Rect(labelW, barY, maxBarW, barH), 3, 3);
            var barW = (emission / maxUv) * maxBarW;
            dc.DrawRoundedRectangle(barFill, null, new Rect(labelW, barY, Math.Max(3, barW), barH), 3, 3);
            var valTxt = new FormattedText($"{emission:F2}", CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 9, textBrush, dpi);
            dc.DrawText(valTxt, new Point(ActualWidth - valTxt.Width - 4, y + Math.Max(0, (rowH - valTxt.Height) * 0.5)));
        }
    }

    private static Color HeatColor(double t)
    {
        var r = (byte)Math.Clamp(255 * Math.Min(1.0, Math.Max(0.0, 1.5 * t)), 0, 255);
        var g = (byte)Math.Clamp(255 * (1.0 - Math.Abs(t - 0.5) * 1.8), 0, 255);
        var b = (byte)Math.Clamp(255 * Math.Min(1.0, Math.Max(0.0, 1.5 * (1.0 - t))), 0, 255);
        return Color.FromRgb(r, g, b);
    }
}
