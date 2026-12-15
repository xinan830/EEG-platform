using System.Globalization;
using System.Windows;
using System.Windows.Input;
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

    public static readonly DependencyProperty MetricLabelProperty =
        DependencyProperty.Register(nameof(MetricLabel), typeof(string),
            typeof(DynamicConnectivityMatrixControl),
            new FrameworkPropertyMetadata("连接强度", FrameworkPropertyMetadataOptions.AffectsRender));

    private int hoveredRow = -1;
    private int hoveredCol = -1;

    internal Rect MatrixBounds { get; private set; } = Rect.Empty;
    internal (int Row, int Col, double Value)? HoveredCell { get; private set; }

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

    public string? MetricLabel
    {
        get => (string?)GetValue(MetricLabelProperty);
        set => SetValue(MetricLabelProperty, value);
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        UpdateHoverAt(e.GetPosition(this));
    }

    internal void UpdateHoverAt(Point pt)
    {
        if (State is null || Channels.Count == 0 || State.MeanMatrix.Count != Channels.Count ||
            MatrixBounds.IsEmpty || !MatrixBounds.Contains(pt))
        {
            ClearHover();
            return;
        }

        var n = Channels.Count;
        var col = Math.Clamp((int)((pt.X - MatrixBounds.Left) / (MatrixBounds.Width / n)), 0, n - 1);
        var row = Math.Clamp((int)((pt.Y - MatrixBounds.Top) / (MatrixBounds.Height / n)), 0, n - 1);
        var val = row < State.MeanMatrix.Count && col < State.MeanMatrix[row].Count ? State.MeanMatrix[row][col] : 0.0;
        Cursor = Cursors.Cross;
        if (row != hoveredRow || col != hoveredCol)
        {
            hoveredRow = row;
            hoveredCol = col;
            HoveredCell = (row, col, val);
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
        if (hoveredRow < 0 && hoveredCol < 0 && HoveredCell is null) return;
        hoveredRow = -1;
        hoveredCol = -1;
        HoveredCell = null;
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        dc.DrawRectangle(Brushes.Transparent, null, new Rect(0, 0, ActualWidth, ActualHeight));
        if (ActualWidth < 100 || ActualHeight < 100)
        {
            MatrixBounds = Rect.Empty;
            return;
        }

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var typeface = new Typeface("Segoe UI");
        if (State is null || Channels.Count == 0 || State.MeanMatrix.Count != Channels.Count)
        {
            MatrixBounds = Rect.Empty;
            var empty = new FormattedText("等待状态平均矩阵…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                typeface, 11, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        var maxLabelW = 0.0;
        var probeH = 12.0;
        foreach (var ch in Channels)
        {
            var probe = new FormattedText(ch, CultureInfo.InvariantCulture, FlowDirection.LeftToRight, typeface, 9.5, Brushes.Black, dpi);
            if (probe.Width > maxLabelW) maxLabelW = probe.Width;
            probeH = probe.Height;
        }

        var marginL = Math.Clamp(Math.Ceiling(maxLabelW) + 12, 42, 78);
        var marginB = Math.Clamp(Math.Ceiling(maxLabelW * 0.72 + probeH * 0.72 + 12), 34, 74);
        const double marginT = 10, marginR = 54;
        var side = Math.Max(40, Math.Min(ActualWidth - marginL - marginR, ActualHeight - marginT - marginB));
        var offsetX = Math.Max(0, (ActualWidth - (marginL + side + marginR)) * 0.5);
        var rect = new Rect(offsetX + marginL, marginT, side, side);
        MatrixBounds = rect;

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

        var hasHover = hoveredRow >= 0 && hoveredRow < n && hoveredCol >= 0 && hoveredCol < n;
        if (hasHover)
        {
            var bandBrush = new SolidColorBrush(Color.FromArgb(26, 255, 255, 255));
            dc.DrawRectangle(bandBrush, null, new Rect(rect.Left, rect.Top + hoveredRow * cell, side, cell));
            dc.DrawRectangle(bandBrush, null, new Rect(rect.Left + hoveredCol * cell, rect.Top, cell, side));
            var cellRect = new Rect(rect.Left + hoveredCol * cell, rect.Top + hoveredRow * cell, cell, cell);
            dc.DrawRectangle(null, new Pen(Brushes.White, 2.0), cellRect);
            dc.DrawRectangle(null, new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 1.2), cellRect);
        }

        var labelSize = Math.Clamp(cell * 0.52, 8.5, 10.5);
        var lblHeight = new FormattedText("Ag", CultureInfo.InvariantCulture, FlowDirection.LeftToRight, typeface, labelSize, Brushes.Black, dpi).Height;
        var yStep = Math.Max(1, (int)Math.Ceiling((lblHeight + 1.0) / Math.Max(1.0, cell)));
        var xStep = Math.Max(1, (int)Math.Ceiling((lblHeight + 1.5) / Math.Max(1.0, cell * 0.7071)));
        var axisBrush = new SolidColorBrush(Color.FromRgb(71, 85, 105));
        var activeAxisBrush = new SolidColorBrush(Color.FromRgb(15, 23, 42));
        var boldTypeface = new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal);

        for (var i = 0; i < n; i++)
        {
            var isHovered = hasHover && i == hoveredRow;
            if (i % yStep != 0 && !isHovered) continue;
            var lbl = new FormattedText(Channels[i], CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                isHovered ? boldTypeface : typeface, labelSize, isHovered ? activeAxisBrush : axisBrush, dpi);
            dc.DrawText(lbl, new Point(rect.Left - lbl.Width - 6, rect.Top + (i + 0.5) * cell - lbl.Height / 2));
        }

        for (var i = 0; i < n; i++)
        {
            var isHovered = hasHover && i == hoveredCol;
            if (i % xStep != 0 && !isHovered) continue;
            var lbl = new FormattedText(Channels[i], CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                isHovered ? boldTypeface : typeface, labelSize, isHovered ? activeAxisBrush : axisBrush, dpi);
            var anchor = new Point(rect.Left + (i + 0.5) * cell, rect.Bottom + 6);
            dc.PushTransform(new RotateTransform(-45, anchor.X, anchor.Y));
            dc.DrawText(lbl, new Point(anchor.X - lbl.Width, anchor.Y - lbl.Height * 0.5));
            dc.Pop();
        }

        // One absolute scale across every state; equal colors mean equal weights.
        var legend = new Rect(rect.Right + 12, rect.Top, 12, side);
        var gradient = new LinearGradientBrush(MapHeat(0), MapHeat(1), new Point(0, 1), new Point(0, 0));
        var legendBorder = new Pen(new SolidColorBrush(Color.FromRgb(203, 213, 225)), 1.0);
        dc.DrawRoundedRectangle(gradient, legendBorder, legend, 2.5, 2.5);
        foreach (var value in new[] { 0.0, 0.5, 1.0 })
        {
            var label = new FormattedText(value.ToString("F1", CultureInfo.InvariantCulture),
                CultureInfo.InvariantCulture, FlowDirection.LeftToRight, typeface, 9, axisBrush, dpi);
            dc.DrawText(label, new Point(legend.Right + 4,
                Math.Clamp(legend.Bottom - value * side - label.Height / 2, legend.Top, legend.Bottom - label.Height)));
        }

        if (hasHover)
        {
            var val = State.MeanMatrix[hoveredRow][hoveredCol];
            var swatchColor = hoveredRow == hoveredCol ? Color.FromRgb(241, 245, 249) : MapHeat(val);
            var metricName = string.IsNullOrWhiteSpace(MetricLabel) ? "连接强度" : MetricLabel!;
            DrawHoverCallout(dc, dpi, rect, cell, hoveredRow, hoveredCol, val, swatchColor, metricName);
        }
    }

    private void DrawHoverCallout(
        DrawingContext dc, double dpi, Rect rect, double cell, int row, int col,
        double val, Color swatchColor, string metricName)
    {
        var semiBold = new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal);
        var bold = new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal);
        var titleText = row == col ? $"{Channels[row]}（自连接）" : $"{Channels[row]} ↔ {Channels[col]}";
        var valueText = row == col ? "对角线（自身导联）" : $"{metricName}：{val:F4}";

        var titleFt = new FormattedText(titleText, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            semiBold, 10.5, Brushes.White, dpi);
        var valFt = new FormattedText(valueText, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            bold, 10.5, new SolidColorBrush(Color.FromRgb(248, 250, 252)), dpi);

        var cardW = Math.Max(titleFt.Width, valFt.Width + 14) + 18;
        var cardH = titleFt.Height + valFt.Height + 14;
        var cellRect = new Rect(rect.Left + col * cell, rect.Top + row * cell, cell, cell);

        var x = cellRect.Right + 10;
        if (x + cardW > ActualWidth - 6)
            x = cellRect.Left - cardW - 10;
        x = Math.Clamp(x, 4, Math.Max(4, ActualWidth - cardW - 4));
        var y = Math.Clamp(cellRect.Top + (cellRect.Height - cardH) * 0.5, 4, Math.Max(4, ActualHeight - cardH - 4));

        var cardRect = new Rect(x, y, cardW, cardH);
        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(40, 15, 23, 42)), null,
            new Rect(x, y + 2, cardW, cardH), 6, 6);
        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(240, 15, 23, 42)),
            new Pen(new SolidColorBrush(Color.FromRgb(100, 116, 139)), 1.0), cardRect, 6, 6);

        dc.DrawText(titleFt, new Point(x + 9, y + 6));
        var swatchY = y + 6 + titleFt.Height + 2 + (valFt.Height - 8) * 0.5;
        dc.DrawRoundedRectangle(new SolidColorBrush(swatchColor),
            new Pen(new SolidColorBrush(Color.FromArgb(140, 255, 255, 255)), 0.8),
            new Rect(x + 9, swatchY, 8, 8), 2, 2);
        dc.DrawText(valFt, new Point(x + 23, y + 6 + titleFt.Height + 2));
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
