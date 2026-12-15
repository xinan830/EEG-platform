using System.Globalization;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrainPlatform.Desktop.Shared.Controls.Topomap;

/// <summary>Builds rim-bled Bgra32 bitmaps and aligns them cleanly to the circular head clip.</summary>
internal static class TopomapBitmapBuilder
{
    internal static byte[] BuildPixelBuffer(
        IReadOnlyList<IReadOnlyList<double?>> gridValues,
        int width,
        int height,
        Func<double, Color> colorMapper,
        byte alpha = 255)
    {
        var pixels = new byte[width * height * 4];
        if (width <= 0 || height <= 0 || gridValues.Count == 0)
            return pixels;

        var valid = new bool[height, width];
        var values = new double[height, width];
        var rowLimit = Math.Min(height, gridValues.Count);
        for (var r = 0; r < rowLimit; r++)
        {
            var row = gridValues[r];
            var colLimit = Math.Min(width, row.Count);
            for (var c = 0; c < colLimit; c++)
            {
                if (row[c] is not { } v || !double.IsFinite(v)) continue;
                valid[r, c] = true;
                values[r, c] = v;
            }
        }

        // Bleed 3 rings strictly outside the unit head circle (r > 1.0) so bilinear scaling
        // never blends transparent outside-head pixels into the circular clip rim, while keeping
        // any null cells inside the head circle (e.g. convex-hull masks) strictly transparent.
        var nextValid = new bool[height, width];
        var nextValues = new double[height, width];
        for (var pass = 0; pass < 3; pass++)
        {
            Array.Copy(valid, nextValid, valid.Length);
            Array.Copy(values, nextValues, values.Length);
            var changed = false;
            for (var r = 0; r < height; r++)
            {
                var y = height > 1 ? -1.0 + 2.0 * r / (height - 1) : 0.0;
                for (var c = 0; c < width; c++)
                {
                    if (valid[r, c]) continue;
                    var x = width > 1 ? -1.0 + 2.0 * c / (width - 1) : 0.0;
                    if (x * x + y * y <= 1.0 + 1e-9) continue;

                    var sum = 0.0;
                    var count = 0;
                    for (var dr = -1; dr <= 1; dr++)
                    {
                        var nr = r + dr;
                        if (nr < 0 || nr >= height) continue;
                        for (var dc = -1; dc <= 1; dc++)
                        {
                            var nc = c + dc;
                            if (nc < 0 || nc >= width || !valid[nr, nc]) continue;
                            sum += values[nr, nc];
                            count++;
                        }
                    }
                    if (count > 0)
                    {
                        nextValid[r, c] = true;
                        nextValues[r, c] = sum / count;
                        changed = true;
                    }
                }
            }
            if (!changed) break;
            Array.Copy(nextValid, valid, valid.Length);
            Array.Copy(nextValues, values, values.Length);
        }

        for (var r = 0; r < height; r++)
        {
            for (var c = 0; c < width; c++)
            {
                if (!valid[r, c]) continue;
                var color = colorMapper(values[r, c]);
                var offset = (r * width + c) * 4;
                pixels[offset] = color.B;
                pixels[offset + 1] = color.G;
                pixels[offset + 2] = color.R;
                pixels[offset + 3] = alpha;
            }
        }
        return pixels;
    }

    internal static BitmapSource? BuildBitmap(
        IReadOnlyList<IReadOnlyList<double?>>? gridValues,
        int width,
        int height,
        Func<double, Color> colorMapper,
        byte alpha = 255)
    {
        if (gridValues is null || width <= 0 || height <= 0 || gridValues.Count == 0)
            return null;

        var pixels = BuildPixelBuffer(gridValues, width, height, colorMapper, alpha);
        var bmp = BitmapSource.Create(width, height, 96, 96, PixelFormats.Bgra32, null, pixels, width * 4);
        bmp.Freeze();
        return bmp;
    }

    internal static Rect ComputeAlignedImageRect(Rect headBounds, int gridWidth, int gridHeight)
    {
        if (headBounds.IsEmpty || gridWidth <= 1 || gridHeight <= 1)
            return headBounds;
        var padX = headBounds.Width / (2.0 * (gridWidth - 1));
        var padY = headBounds.Height / (2.0 * (gridHeight - 1));
        return new Rect(headBounds.X - padX, headBounds.Y - padY, headBounds.Width + 2.0 * padX, headBounds.Height + 2.0 * padY);
    }

    internal static void DrawClippedTopomap(
        DrawingContext dc,
        BitmapSource bitmap,
        Rect headBounds,
        int gridWidth,
        int gridHeight,
        Action<DrawingContext>? overlayInsideClip = null)
    {
        var center = new Point(headBounds.X + headBounds.Width / 2.0, headBounds.Y + headBounds.Height / 2.0);
        var clip = new EllipseGeometry(center, headBounds.Width / 2.0, headBounds.Height / 2.0);
        clip.Freeze();
        dc.PushClip(clip);
        dc.DrawImage(bitmap, ComputeAlignedImageRect(headBounds, gridWidth, gridHeight));
        overlayInsideClip?.Invoke(dc);
        dc.Pop();
    }

    internal static void DrawVerticalColorbar(
        DrawingContext dc,
        Rect barRect,
        double minValue,
        double maxValue,
        Func<double, Color> colorMapper,
        double dpi,
        string unitLabel = "",
        string format = "F2")
    {
        if (barRect.Width < 4 || barRect.Height < 24) return;
        const int steps = 24;
        var stops = new GradientStopCollection(steps + 1);
        for (var i = 0; i <= steps; i++)
        {
            var t = (double)i / steps;
            stops.Add(new GradientStop(colorMapper(1.0 - t), t));
        }
        var brush = new LinearGradientBrush(stops, new Point(0, 0), new Point(0, 1));
        brush.Freeze();
        var borderPen = new Pen(new SolidColorBrush(Color.FromRgb(203, 213, 225)), 1.0);
        borderPen.Freeze();
        dc.DrawRoundedRectangle(brush, borderPen, barRect, 2.5, 2.5);

        var labelBrush = new SolidColorBrush(Color.FromRgb(71, 85, 105));
        var typeface = new Typeface("Segoe UI");
        var midValue = 0.5 * (minValue + maxValue);
        (double Y, string Text)[] ticks =
        [
            (barRect.Top, maxValue.ToString(format, CultureInfo.InvariantCulture)),
            (barRect.Top + barRect.Height * 0.5, midValue.ToString(format, CultureInfo.InvariantCulture)),
            (barRect.Bottom, minValue.ToString(format, CultureInfo.InvariantCulture)),
        ];
        foreach (var (y, text) in ticks)
        {
            var ft = new FormattedText(text, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                typeface, 9.0, labelBrush, dpi);
            var ty = Math.Clamp(y - ft.Height * 0.5, barRect.Top - 2, barRect.Bottom - ft.Height + 2);
            dc.DrawText(ft, new Point(barRect.Right + 4, ty));
        }
        if (!string.IsNullOrEmpty(unitLabel))
        {
            var unitFt = new FormattedText(unitLabel, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                typeface, 8.5, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(unitFt, new Point(barRect.Left - 2, barRect.Top - unitFt.Height - 3));
        }
    }
}
