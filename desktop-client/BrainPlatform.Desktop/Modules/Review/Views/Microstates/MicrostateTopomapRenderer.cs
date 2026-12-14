using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.Controls;

namespace BrainPlatform.Desktop.Modules.Review.Views.Microstates;

/// <summary>Builds frozen RdBu topomap bitmaps and renders full/mini microstate heads.</summary>
public static class MicrostateTopomapRenderer
{
    private static readonly Pen ContourPen = CreateFrozenPen(Color.FromArgb(140, 51, 65, 85), 0.7);
    private static readonly Brush ElectrodeBrush = CreateFrozenBrush(Color.FromRgb(30, 41, 59));

    public static BitmapSource? BuildBitmap(
        IReadOnlyList<IReadOnlyList<double?>>? gridValues,
        int width,
        int height,
        double maxAbsUv)
    {
        if (gridValues is null || width <= 0 || height <= 0 || gridValues.Count == 0)
            return null;

        var pixels = new byte[width * height * 4];
        var safeMax = maxAbsUv > 1e-9 && double.IsFinite(maxAbsUv) ? maxAbsUv : 1.0;

        for (var row = 0; row < Math.Min(height, gridValues.Count); row++)
        {
            var rowValues = gridValues[row];
            for (var col = 0; col < Math.Min(width, rowValues.Count); col++)
            {
                if (rowValues[col] is not { } value || !double.IsFinite(value))
                    continue;
                var color = MicrostatePalette.MapBipolar(value, safeMax);
                var offset = (row * width + col) * 4;
                pixels[offset] = color.B;
                pixels[offset + 1] = color.G;
                pixels[offset + 2] = color.R;
                pixels[offset + 3] = 255;
            }
        }

        var bitmap = BitmapSource.Create(width, height, 96, 96, PixelFormats.Bgra32, null, pixels, width * 4);
        bitmap.Freeze();
        return bitmap;
    }

    public static void DrawFullTopomap(
        DrawingContext dc,
        double width,
        double height,
        MicrostateClassSummary item,
        BitmapSource? bitmap,
        double maxAbsUv,
        double pixelsPerDip)
    {
        var bounds = ScalpMapRenderer.DrawHead(
            dc,
            width,
            height,
            verticalOffset: 4,
            reservedHeight: 14,
            pixelsPerDip: pixelsPerDip,
            fill: false,
            showFrontLabel: false,
            radiusScale: 0.40);
        if (bounds.IsEmpty)
            return;

        if (bitmap is not null)
        {
            var clip = new EllipseGeometry(
                new Point(bounds.X + bounds.Width / 2.0, bounds.Y + bounds.Height / 2.0),
                bounds.Width / 2.0,
                bounds.Height / 2.0);
            clip.Freeze();
            dc.PushClip(clip);
            dc.DrawImage(bitmap, bounds);
            if (item.GridValues.Count > 1)
                DrawContours(dc, item.GridValues, item.GridWidth, item.GridHeight, bounds, maxAbsUv);
            dc.Pop();
        }

        // Redraw crisp head outline over clipped image.
        var center = new Point(bounds.X + bounds.Width / 2.0, bounds.Y + bounds.Height / 2.0);
        var outlinePen = new Pen(new SolidColorBrush(Color.FromRgb(100, 116, 139)), 1.3);
        outlinePen.Freeze();
        dc.DrawEllipse(null, outlinePen, center, bounds.Width / 2.0, bounds.Height / 2.0);

        foreach (var pt in item.Points)
        {
            var pos = ScalpMapRenderer.ToCanvas(pt.X, pt.Y, bounds);
            dc.DrawEllipse(ElectrodeBrush, null, pos, 1.5, 1.5);
        }
    }

    public static void DrawMiniTopomap(
        DrawingContext dc,
        Point center,
        double radius,
        BitmapSource? bitmap,
        Color ringColor)
    {
        var bounds = new Rect(center.X - radius, center.Y - radius, radius * 2.0, radius * 2.0);
        var bgBrush = new SolidColorBrush(Colors.White);
        bgBrush.Freeze();
        dc.DrawEllipse(bgBrush, null, center, radius, radius);

        if (bitmap is not null)
        {
            var clip = new EllipseGeometry(center, radius - 1.5, radius - 1.5);
            clip.Freeze();
            dc.PushClip(clip);
            dc.DrawImage(bitmap, bounds);
            dc.Pop();
        }

        var ringPen = new Pen(new SolidColorBrush(ringColor), 2.4);
        ringPen.Freeze();
        dc.DrawEllipse(null, ringPen, center, radius, radius);
    }

    private static void DrawContours(
        DrawingContext dc,
        IReadOnlyList<IReadOnlyList<double?>> values,
        int width,
        int height,
        Rect bounds,
        double maxAbsUv)
    {
        var safeMax = maxAbsUv > 1e-9 ? maxAbsUv : 1.0;
        var geometry = new StreamGeometry();
        using (var ctx = geometry.Open())
        {
            double[] levels = [-0.65 * safeMax, -0.3 * safeMax, 0.0, 0.3 * safeMax, 0.65 * safeMax];
            var rows = Math.Min(height, values.Count);
            foreach (var level in levels)
            {
                for (var r = 0; r < rows - 1; r++)
                {
                    var top = values[r];
                    var bot = values[r + 1];
                    var cols = Math.Min(width, Math.Min(top.Count, bot.Count));
                    for (var c = 0; c < cols - 1; c++)
                    {
                        if (top[c] is not { } v00 || top[c + 1] is not { } v10 ||
                            bot[c + 1] is not { } v11 || bot[c] is not { } v01)
                            continue;
                        var p00 = GridPoint(bounds, c, r, width, height);
                        var p10 = GridPoint(bounds, c + 1, r, width, height);
                        var p11 = GridPoint(bounds, c + 1, r + 1, width, height);
                        var p01 = GridPoint(bounds, c, r + 1, width, height);
                        var crossings = 0;
                        var first = default(Point);
                        AddCrossing(ctx, v00, v10, p00, p10, level, ref crossings, ref first);
                        AddCrossing(ctx, v10, v11, p10, p11, level, ref crossings, ref first);
                        AddCrossing(ctx, v11, v01, p11, p01, level, ref crossings, ref first);
                        AddCrossing(ctx, v01, v00, p01, p00, level, ref crossings, ref first);
                    }
                }
            }
        }
        geometry.Freeze();
        dc.DrawGeometry(null, ContourPen, geometry);
    }

    private static void AddCrossing(
        StreamGeometryContext ctx,
        double aVal,
        double bVal,
        Point aPt,
        Point bPt,
        double level,
        ref int crossings,
        ref Point first)
    {
        if ((aVal < level) == (bVal < level))
            return;
        var ratio = (level - aVal) / (bVal - aVal);
        var pt = aPt + (bPt - aPt) * ratio;
        if (crossings++ % 2 == 0)
        {
            first = pt;
            return;
        }
        ctx.BeginFigure(first, isFilled: false, isClosed: false);
        ctx.LineTo(pt, isStroked: true, isSmoothJoin: false);
    }

    private static Point GridPoint(Rect bounds, int col, int row, int width, int height)
    {
        var x = -1.0 + 2.0 * col / Math.Max(1, width - 1);
        var y = -1.0 + 2.0 * row / Math.Max(1, height - 1);
        return ScalpMapRenderer.ToCanvas(x, y, bounds);
    }

    private static Pen CreateFrozenPen(Color color, double thickness)
    {
        var pen = new Pen(CreateFrozenBrush(color), thickness);
        pen.Freeze();
        return pen;
    }

    private static Brush CreateFrozenBrush(Color color)
    {
        var brush = new SolidColorBrush(color);
        brush.Freeze();
        return brush;
    }
}
