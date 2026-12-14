using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Modules.Review.Views.Entropy;

public sealed class EntropyTopomapControl : FrameworkElement
{
    public static readonly DependencyProperty TopomapProperty =
        DependencyProperty.Register(nameof(Topomap), typeof(EntropyTopomapDto), typeof(EntropyTopomapControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender, OnChanged));

    public static readonly DependencyProperty SelectedChannelProperty =
        DependencyProperty.Register(nameof(SelectedChannel), typeof(string), typeof(EntropyTopomapControl),
            new FrameworkPropertyMetadata(string.Empty, FrameworkPropertyMetadataOptions.AffectsRender));

    public EntropyTopomapDto? Topomap { get => (EntropyTopomapDto?)GetValue(TopomapProperty); set => SetValue(TopomapProperty, value); }
    public string SelectedChannel { get => (string)GetValue(SelectedChannelProperty); set => SetValue(SelectedChannelProperty, value); }

    public event EventHandler<string>? ChannelSelected;

    private WriteableBitmap? bitmap;
    private Rect headBounds;

    public EntropyTopomapControl()
    {
        ClipToBounds = true;
        Cursor = Cursors.Hand;
    }

    private static void OnChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is EntropyTopomapControl ctrl) { ctrl.bitmap = null; ctrl.InvalidateVisual(); }
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (Topomap is not { Available: true, Points.Count: > 0 } || headBounds.IsEmpty) return;
        var pos = e.GetPosition(this);
        string? nearest = null;
        var bestDistSq = 22.0 * 22.0;
        foreach (var pt in Topomap.Points)
        {
            var cp = ScalpMapRenderer.ToCanvas(pt.X, pt.Y, headBounds);
            var dx = pos.X - cp.X;
            var dy = pos.Y - cp.Y;
            var d2 = dx * dx + dy * dy;
            if (d2 < bestDistSq) { bestDistSq = d2; nearest = pt.Channel; }
        }
        if (!string.IsNullOrEmpty(nearest))
        {
            SelectedChannel = nearest;
            ChannelSelected?.Invoke(this, nearest);
        }
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 80 || ActualHeight < 80) return;

        var map = Topomap;
        if (map is null || !map.Available || map.GridWidth <= 0 || map.GridHeight <= 0)
        {
            var dpiEmpty = VisualTreeHelper.GetDpi(this).PixelsPerDip;
            ScalpMapRenderer.DrawHead(dc, ActualWidth, ActualHeight, 4, 16, dpiEmpty, fill: true, showFrontLabel: false, radiusScale: 0.39);
            var msg = new FormattedText(map?.UnavailableReason ?? "等待熵值数据…",
                CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpiEmpty)
            { MaxTextWidth = Math.Max(100, ActualWidth - 24), TextAlignment = TextAlignment.Center };
            dc.DrawText(msg, new Point((ActualWidth - msg.Width) / 2, ActualHeight / 2 - msg.Height / 2));
            return;
        }

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        headBounds = ScalpMapRenderer.DrawHead(
            dc, ActualWidth, ActualHeight, verticalOffset: 4, reservedHeight: 16,
            pixelsPerDip: dpi, fill: false, showFrontLabel: false, radiusScale: 0.39);
        if (headBounds.IsEmpty) return;

        var center = new Point(headBounds.X + headBounds.Width / 2, headBounds.Y + headBounds.Height / 2);
        dc.DrawEllipse(new SolidColorBrush(Color.FromRgb(241, 245, 249)), null,
            center, headBounds.Width / 2, headBounds.Height / 2);

        bitmap ??= RebuildBitmap(map);
        if (bitmap is not null)
        {
            var clip = new EllipseGeometry(center, headBounds.Width / 2, headBounds.Height / 2);
            clip.Freeze();
            dc.PushClip(clip);
            dc.DrawImage(bitmap, headBounds);
            dc.Pop();
        }

        ScalpMapRenderer.DrawHead(dc, ActualWidth, ActualHeight, verticalOffset: 4, reservedHeight: 16,
            pixelsPerDip: dpi, fill: false, showFrontLabel: false, radiusScale: 0.39);

        var dotBrush = new SolidColorBrush(Color.FromRgb(15, 23, 42));
        var ringPen = new Pen(Brushes.White, 1.0);
        foreach (var pt in map.Points)
        {
            var pos = ScalpMapRenderer.ToCanvas(pt.X, pt.Y, headBounds);
            var isSelected = string.Equals(pt.Channel, SelectedChannel, StringComparison.OrdinalIgnoreCase);
            if (isSelected)
            {
                dc.DrawEllipse(Brushes.White, new Pen(dotBrush, 2.0), pos, 5.2, 5.2);
                var label = new FormattedText(pt.Channel, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                    new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal),
                    9.5, dotBrush, dpi);
                var dx = pt.X <= 0 ? -(label.Width + 12) : 8.0;
                var dy = pt.Y <= 0 ? 5.0 : -(label.Height + 5.0);
                var boxX = Math.Clamp(pos.X + dx, 2.0, Math.Max(2.0, ActualWidth - label.Width - 6.0));
                var boxY = Math.Clamp(pos.Y + dy, 2.0, Math.Max(2.0, ActualHeight - label.Height - 4.0));
                dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(230, 255, 255, 255)),
                    new Pen(new SolidColorBrush(Color.FromRgb(203, 213, 225)), 0.8),
                    new Rect(boxX, boxY, label.Width + 4, label.Height + 1), 2, 2);
                dc.DrawText(label, new Point(boxX + 2, boxY));
            }
            else
            {
                dc.DrawEllipse(dotBrush, ringPen, pos, 2.8, 2.8);
            }
        }
    }

    private static WriteableBitmap? RebuildBitmap(EntropyTopomapDto map)
    {
        int w = map.GridWidth, h = map.GridHeight;
        if (w <= 0 || h <= 0 || map.GridValues.Count != h
            || map.MinValue is not { } minValue || map.MaxValue is not { } maxValue) return null;
        var span = Math.Max(0.05, maxValue - minValue);
        var pixels = new byte[w * h * 4];
        for (var y = 0; y < h; y++)
        {
            var row = map.GridValues[y];
            for (var x = 0; x < w; x++)
            {
                var idx = (y * w + x) * 4;
                if (x >= row.Count || row[x] is not { } v || !double.IsFinite(v)) { pixels[idx + 3] = 0; continue; }
                var t = Math.Clamp((v - minValue) / span, 0.0, 1.0);
                var c = MapSequential(t);
                pixels[idx] = c.B; pixels[idx + 1] = c.G; pixels[idx + 2] = c.R; pixels[idx + 3] = 235;
            }
        }
        var wb = new WriteableBitmap(w, h, 96, 96, PixelFormats.Bgra32, null);
        wb.WritePixels(new Int32Rect(0, 0, w, h), pixels, w * 4, 0);
        wb.Freeze();
        return wb;
    }

    private static Color MapSequential(double t)
    {
        t = Math.Clamp(t, 0.0, 1.0);
        (double Stop, (byte R, byte G, byte B) Color)[] stops =
        [
            (0.00, (49, 46, 129)),
            (0.35, (14, 116, 144)),
            (0.70, (245, 158, 11)),
            (1.00, (220, 38, 38)),
        ];
        for (var i = 0; i < stops.Length - 1; i++)
        {
            var (s0, c0) = stops[i];
            var (s1, c1) = stops[i + 1];
            if (t <= s1)
            {
                var r = (t - s0) / Math.Max(1e-9, s1 - s0);
                return Color.FromRgb(
                    (byte)Math.Round(c0.R + (c1.R - c0.R) * r),
                    (byte)Math.Round(c0.G + (c1.G - c0.G) * r),
                    (byte)Math.Round(c0.B + (c1.B - c0.B) * r));
            }
        }
        return Color.FromRgb(220, 38, 38);
    }
}
