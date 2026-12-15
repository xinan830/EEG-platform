using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>Renders a centered symmetric EEG functional connectivity matrix with -45° labels and colorbar.</summary>
public sealed class ConnectivityMatrixControl : FrameworkElement
{
    public static readonly DependencyProperty ChannelsProperty = DependencyProperty.Register(
        nameof(Channels), typeof(IReadOnlyList<string>), typeof(ConnectivityMatrixControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty MatrixProperty = DependencyProperty.Register(
        nameof(Matrix), typeof(IReadOnlyList<IReadOnlyList<double>>), typeof(ConnectivityMatrixControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ThresholdProperty = DependencyProperty.Register(
        nameof(Threshold), typeof(double), typeof(ConnectivityMatrixControl),
        new FrameworkPropertyMetadata(0.30d, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty MetricLabelProperty = DependencyProperty.Register(
        nameof(MetricLabel), typeof(string), typeof(ConnectivityMatrixControl),
        new FrameworkPropertyMetadata("去偏平方 wPLI", FrameworkPropertyMetadataOptions.AffectsRender));

    private static readonly (double Stop, Color Color)[] TurboStops =
    [
        (0.00, Color.FromRgb(48, 18, 59)),
        (0.25, Color.FromRgb(42, 118, 224)),
        (0.50, Color.FromRgb(40, 188, 134)),
        (0.75, Color.FromRgb(245, 194, 48)),
        (1.00, Color.FromRgb(180, 28, 16)),
    ];

    private int hoveredRow = -1;
    private int hoveredCol = -1;
    private Rect gridBounds;

    public IReadOnlyList<string>? Channels
    {
        get => (IReadOnlyList<string>?)GetValue(ChannelsProperty);
        set => SetValue(ChannelsProperty, value);
    }

    public IReadOnlyList<IReadOnlyList<double>>? Matrix
    {
        get => (IReadOnlyList<IReadOnlyList<double>>?)GetValue(MatrixProperty);
        set => SetValue(MatrixProperty, value);
    }

    public double Threshold
    {
        get => (double)GetValue(ThresholdProperty);
        set => SetValue(ThresholdProperty, value);
    }

    public string? MetricLabel
    {
        get => (string?)GetValue(MetricLabelProperty);
        set => SetValue(MetricLabelProperty, value);
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        var channels = Channels;
        var matrix = Matrix;
        if (channels is null || matrix is null || channels.Count == 0 || !gridBounds.Contains(e.GetPosition(this)))
        {
            ClearHover();
            return;
        }
        var pt = e.GetPosition(this);
        var n = channels.Count;
        var col = Math.Clamp((int)((pt.X - gridBounds.X) / (gridBounds.Width / n)), 0, n - 1);
        var row = Math.Clamp((int)((pt.Y - gridBounds.Y) / (gridBounds.Height / n)), 0, n - 1);
        Cursor = Cursors.Cross;
        if (row != hoveredRow || col != hoveredCol)
        {
            hoveredRow = row;
            hoveredCol = col;
            InvalidateVisual();
        }
    }

    protected override void OnMouseLeave(MouseEventArgs e)
    {
        base.OnMouseLeave(e);
        ClearHover();
    }

    private void ClearHover()
    {
        Cursor = null;
        if (hoveredRow < 0 && hoveredCol < 0) return;
        hoveredRow = hoveredCol = -1;
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, ActualWidth, ActualHeight));
        var channels = Channels;
        var matrix = Matrix;
        if (channels is null || matrix is null || channels.Count < 2 || matrix.Count != channels.Count)
        {
            gridBounds = Rect.Empty;
            var emptyText = CreateText("暂无功能连接矩阵数据", 12, Color.FromRgb(100, 116, 139));
            dc.DrawText(emptyText, new Point(Math.Max(12, (ActualWidth - emptyText.Width) * 0.5),
                Math.Max(12, (ActualHeight - emptyText.Height) * 0.5)));
            return;
        }

        const double padLeft = 58;
        const double padTop = 54;
        const double colorbarArea = 68;
        const double padBottom = 16;
        var size = Math.Max(48, Math.Min(ActualWidth - padLeft - colorbarArea - 16, ActualHeight - padTop - padBottom));
        var totalContentWidth = padLeft + size + colorbarArea;
        var totalContentHeight = padTop + size + padBottom;
        var originX = padLeft + Math.Max(0, (ActualWidth - totalContentWidth) * 0.5);
        var originY = padTop + Math.Max(0, (ActualHeight - totalContentHeight) * 0.5);

        gridBounds = new Rect(originX, originY, size, size);
        var n = channels.Count;
        var cell = size / n;
        var threshold = Threshold;
        var diagBrush = new SolidColorBrush(Color.FromRgb(226, 232, 240));
        var gridPen = new Pen(new SolidColorBrush(Color.FromArgb(40, 148, 163, 184)), 0.5);
        var labelSize = Math.Clamp(cell * 0.50, 8.5, 11);

        var hasHover = hoveredRow >= 0 && hoveredCol >= 0 && hoveredRow < n && hoveredCol < n;
        for (var r = 0; r < n; r++)
        {
            var isHoverRow = hasHover && r == hoveredRow;
            var rowLabel = CreateText(channels[r], labelSize,
                isHoverRow ? Color.FromRgb(15, 23, 42) : Color.FromRgb(51, 65, 85), isHoverRow);
            dc.DrawText(rowLabel, new Point(Math.Max(6, originX - rowLabel.Width - 7), originY + r * cell + (cell - rowLabel.Height) * 0.5));

            var isHoverCol = hasHover && r == hoveredCol;
            var colLabel = CreateText(channels[r], labelSize,
                isHoverCol ? Color.FromRgb(15, 23, 42) : Color.FromRgb(51, 65, 85), isHoverCol);
            var anchor = new Point(originX + r * cell + cell * 0.45, originY - 6);
            dc.PushTransform(new RotateTransform(-45, anchor.X, anchor.Y));
            dc.DrawText(colLabel, new Point(anchor.X, anchor.Y - colLabel.Height * 0.5));
            dc.Pop();

            var row = matrix[r];
            for (var c = 0; c < n; c++)
            {
                var rect = new Rect(originX + c * cell, originY + r * cell, cell, cell);
                if (r == c)
                {
                    dc.DrawRectangle(diagBrush, gridPen, rect);
                    continue;
                }
                var val = c < row.Count ? Math.Clamp(row[c], 0d, 1d) : 0d;
                var col = EvalTurbo(val);
                if (val < threshold) col = BlendWithWhite(col, 0.74);
                dc.DrawRectangle(new SolidColorBrush(col), gridPen, rect);
            }
        }

        dc.DrawRoundedRectangle(null, new Pen(new SolidColorBrush(Color.FromRgb(203, 213, 225)), 1.0), gridBounds, 2, 2);

        if (hasHover)
        {
            var bandBrush = new SolidColorBrush(Color.FromArgb(26, 255, 255, 255));
            dc.DrawRectangle(bandBrush, null, new Rect(originX, originY + hoveredRow * cell, size, cell));
            dc.DrawRectangle(bandBrush, null, new Rect(originX + hoveredCol * cell, originY, cell, size));
            var hlRect = new Rect(originX + hoveredCol * cell, originY + hoveredRow * cell, cell, cell);
            dc.DrawRectangle(null, new Pen(Brushes.White, 2.0), hlRect);
            dc.DrawRectangle(null, new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 1.2), hlRect);
        }

        DrawColorbar(dc, originX + size + 16, originY, size, threshold);

        if (hasHover)
        {
            var val = hoveredRow < matrix.Count && hoveredCol < matrix[hoveredRow].Count ? Math.Clamp(matrix[hoveredRow][hoveredCol], 0d, 1d) : 0d;
            var swatchColor = hoveredRow == hoveredCol ? Color.FromRgb(226, 232, 240) : EvalTurbo(val);
            if (hoveredRow != hoveredCol && val < threshold) swatchColor = BlendWithWhite(swatchColor, 0.74);
            DrawHoverCallout(dc, channels, originX, originY, cell, hoveredRow, hoveredCol, val, swatchColor);
        }
    }

    private void DrawHoverCallout(
        DrawingContext dc, IReadOnlyList<string> channels, double originX, double originY, double cell,
        int row, int col, double val, Color swatchColor)
    {
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var semiBold = new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal);
        var bold = new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal);
        var metricName = string.IsNullOrWhiteSpace(MetricLabel) ? "连接强度" : MetricLabel!;
        var titleText = row == col ? $"{channels[row]}（自身导联）" : $"{channels[row]} ↔ {channels[col]}";
        var valueText = row == col ? "对角线（自身导联）" : $"{metricName}：{val:F4}";

        var titleFt = new FormattedText(titleText, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            semiBold, 10.5, Brushes.White, dpi);
        var valFt = new FormattedText(valueText, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            bold, 10.5, new SolidColorBrush(Color.FromRgb(248, 250, 252)), dpi);

        var cardW = Math.Max(titleFt.Width, valFt.Width + 14) + 18;
        var cardH = titleFt.Height + valFt.Height + 14;
        var cellRect = new Rect(originX + col * cell, originY + row * cell, cell, cell);

        var x = cellRect.Right + 10;
        if (x + cardW > ActualWidth - 6)
            x = cellRect.Left - cardW - 10;
        x = Math.Clamp(x, 4, Math.Max(4, ActualWidth - cardW - 4));
        var y = Math.Clamp(cellRect.Top + (cellRect.Height - cardH) * 0.5, 4, Math.Max(4, ActualHeight - cardH - 4));

        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(40, 15, 23, 42)), null,
            new Rect(x, y + 2, cardW, cardH), 6, 6);
        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(240, 15, 23, 42)),
            new Pen(new SolidColorBrush(Color.FromRgb(100, 116, 139)), 1.0),
            new Rect(x, y, cardW, cardH), 6, 6);

        dc.DrawText(titleFt, new Point(x + 9, y + 6));
        var swatchY = y + 6 + titleFt.Height + 2 + (valFt.Height - 8) * 0.5;
        dc.DrawRoundedRectangle(new SolidColorBrush(swatchColor),
            new Pen(new SolidColorBrush(Color.FromArgb(140, 255, 255, 255)), 0.8),
            new Rect(x + 9, swatchY, 8, 8), 2, 2);
        dc.DrawText(valFt, new Point(x + 23, y + 6 + titleFt.Height + 2));
    }

    private void DrawColorbar(DrawingContext dc, double barX, double barY, double barHeight, double threshold)
    {
        const double barWidth = 13;
        var grad = new LinearGradientBrush { StartPoint = new Point(0, 1), EndPoint = new Point(0, 0) };
        foreach (var (stop, color) in TurboStops)
            grad.GradientStops.Add(new GradientStop(color, stop));
        var barRect = new Rect(barX, barY, barWidth, barHeight);
        dc.DrawRoundedRectangle(grad, new Pen(new SolidColorBrush(Color.FromRgb(203, 213, 225)), 0.8), barRect, 3, 3);

        var threshY = barY + (1.0 - Math.Clamp(threshold, 0d, 1d)) * barHeight;
        dc.DrawLine(new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 1.5),
            new Point(barX - 2, threshY), new Point(barX + barWidth + 2, threshY));

        foreach (var (ratio, text) in new[] { (1.0, "1.00"), (0.5, "0.50"), (0.0, "0.00") })
        {
            var tick = CreateText(text, 9.5, Color.FromRgb(71, 85, 105));
            dc.DrawText(tick, new Point(barX + barWidth + 5, barY + (1.0 - ratio) * barHeight - tick.Height * 0.5));
        }
    }

    private FormattedText CreateText(string text, double size, Color color, bool bold = false) =>
        new(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, bold ? FontWeights.Bold : FontWeights.Normal, FontStretches.Normal),
            size, new SolidColorBrush(color), VisualTreeHelper.GetDpi(this).PixelsPerDip);

    private static Color EvalTurbo(double t)
    {
        t = Math.Clamp(t, 0d, 1d);
        for (var i = 0; i < TurboStops.Length - 1; i++)
        {
            var (s0, c0) = TurboStops[i];
            var (s1, c1) = TurboStops[i + 1];
            if (t <= s1)
            {
                var f = (t - s0) / Math.Max(1e-9, s1 - s0);
                return Color.FromRgb(
                    (byte)Math.Round(c0.R + (c1.R - c0.R) * f),
                    (byte)Math.Round(c0.G + (c1.G - c0.G) * f),
                    (byte)Math.Round(c0.B + (c1.B - c0.B) * f));
            }
        }
        return TurboStops[^1].Color;
    }

    private static Color BlendWithWhite(Color c, double whiteRatio) => Color.FromRgb(
        (byte)Math.Round(c.R * (1 - whiteRatio) + 248 * whiteRatio),
        (byte)Math.Round(c.G * (1 - whiteRatio) + 250 * whiteRatio),
        (byte)Math.Round(c.B * (1 - whiteRatio) + 252 * whiteRatio));
}
