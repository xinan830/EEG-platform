using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.Controls;

namespace BrainPlatform.Desktop.Modules.Review.Views.Specparam;

/// <summary>Interactive whole-scalp 1/f Exponent topomap; clicking an electrode switches the active channel.</summary>
public sealed class SpecparamExponentTopomapControl : FrameworkElement
{
    private BitmapSource? _bitmap;
    private Rect _headBounds = Rect.Empty;

    public event Action<string>? ChannelSelected;

    public static readonly DependencyProperty TopomapProperty = DependencyProperty.Register(
        nameof(Topomap), typeof(SpecparamTopomapDto), typeof(SpecparamExponentTopomapControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender, OnTopomapChanged));

    public static readonly DependencyProperty SelectedChannelProperty = DependencyProperty.Register(
        nameof(SelectedChannel), typeof(string), typeof(SpecparamExponentTopomapControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public SpecparamTopomapDto? Topomap
    {
        get => (SpecparamTopomapDto?)GetValue(TopomapProperty);
        set => SetValue(TopomapProperty, value);
    }

    public string? SelectedChannel
    {
        get => (string?)GetValue(SelectedChannelProperty);
        set => SetValue(SelectedChannelProperty, value);
    }

    public SpecparamExponentTopomapControl()
    {
        Cursor = Cursors.Hand;
        MouseLeftButtonDown += OnMouseLeftDown;
    }

    private static void OnTopomapChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is SpecparamExponentTopomapControl ctl)
        {
            ctl.RebuildBitmap();
            ctl.InvalidateVisual();
        }
    }

    private void RebuildBitmap()
    {
        var map = Topomap;
        if (map is null || !map.Available || map.GridWidth <= 0 || map.GridHeight <= 0 || map.GridValues.Count == 0)
        {
            _bitmap = null;
            return;
        }
        var w = map.GridWidth;
        var h = map.GridHeight;
        var pixels = new byte[w * h * 4];
        var minV = map.MinExponent;
        var span = Math.Max(1e-6, map.MaxExponent - minV);

        for (var r = 0; r < Math.Min(h, map.GridValues.Count); r++)
        {
            var row = map.GridValues[r];
            for (var c = 0; c < Math.Min(w, row.Count); c++)
            {
                if (row[c] is not { } val || !double.IsFinite(val)) continue;
                var color = MapSequential((val - minV) / span);
                var offset = (r * w + c) * 4;
                pixels[offset] = color.B;
                pixels[offset + 1] = color.G;
                pixels[offset + 2] = color.R;
                pixels[offset + 3] = 255;
            }
        }
        var bmp = BitmapSource.Create(w, h, 96, 96, PixelFormats.Bgra32, null, pixels, w * 4);
        bmp.Freeze();
        _bitmap = bmp;
    }

    private void OnMouseLeftDown(object sender, MouseButtonEventArgs e)
    {
        if (Topomap is not { Available: true } map || _headBounds.IsEmpty) return;
        var click = e.GetPosition(this);
        string? bestChannel = null;
        var bestDistSq = 22.0 * 22.0;
        foreach (var pt in map.Points)
        {
            var pos = ScalpMapRenderer.ToCanvas(pt.X, pt.Y, _headBounds);
            var dx = pos.X - click.X;
            var dy = pos.Y - click.Y;
            var distSq = dx * dx + dy * dy;
            if (distSq < bestDistSq)
            {
                bestDistSq = distSq;
                bestChannel = pt.Channel;
            }
        }
        if (!string.IsNullOrWhiteSpace(bestChannel))
            ChannelSelected?.Invoke(bestChannel);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 60 || ActualHeight < 60) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var map = Topomap;
        if (map is null || !map.Available)
        {
            var reason = map?.UnavailableReason ?? "有效皮层电极不足或空间覆盖受限，暂不展示地形图";
            var ft = new FormattedText(reason,
                CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"),
                10.0, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            ft.MaxTextWidth = Math.Max(80, ActualWidth - 16);
            dc.DrawText(ft, new Point(8, Math.Max(8, ActualHeight / 2 - ft.Height / 2)));
            return;
        }

        _headBounds = ScalpMapRenderer.DrawHead(
            dc, ActualWidth, ActualHeight, verticalOffset: 4, reservedHeight: 16,
            pixelsPerDip: dpi, fill: false, showFrontLabel: false, radiusScale: 0.39);
        if (_headBounds.IsEmpty) return;

        var headCenter = new Point(_headBounds.X + _headBounds.Width / 2, _headBounds.Y + _headBounds.Height / 2);
        dc.DrawEllipse(new SolidColorBrush(Color.FromRgb(241, 245, 249)), null,
            headCenter, _headBounds.Width / 2, _headBounds.Height / 2);

        if (_bitmap is null) RebuildBitmap();
        if (_bitmap is not null)
        {
            var clip = new EllipseGeometry(headCenter, _headBounds.Width / 2, _headBounds.Height / 2);
            clip.Freeze();
            dc.PushClip(clip);
            dc.DrawImage(_bitmap, _headBounds);
            dc.Pop();
        }

        var outlinePen = new Pen(new SolidColorBrush(Color.FromRgb(100, 116, 139)), 1.3);
        outlinePen.Freeze();
        dc.DrawEllipse(null, outlinePen,
            new Point(_headBounds.X + _headBounds.Width / 2, _headBounds.Y + _headBounds.Height / 2),
            _headBounds.Width / 2, _headBounds.Height / 2);

        foreach (var pt in map.Points)
        {
            var pos = ScalpMapRenderer.ToCanvas(pt.X, pt.Y, _headBounds);
            var isSelected = string.Equals(pt.Channel, SelectedChannel, StringComparison.OrdinalIgnoreCase);
            if (isSelected)
            {
                dc.DrawEllipse(Brushes.White, new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 2.0), pos, 5.2, 5.2);
                var label = new FormattedText(pt.Channel, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                    new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal),
                    9.5, new SolidColorBrush(Color.FromRgb(15, 23, 42)), dpi);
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
                dc.DrawEllipse(new SolidColorBrush(Color.FromRgb(15, 23, 42)), new Pen(Brushes.White, 0.8), pos, 2.4, 2.4);
            }
        }
    }

    private static Color MapSequential(double t)
    {
        t = Math.Clamp(t, 0.0, 1.0);
        // Deep indigo -> teal -> warm amber -> coral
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
