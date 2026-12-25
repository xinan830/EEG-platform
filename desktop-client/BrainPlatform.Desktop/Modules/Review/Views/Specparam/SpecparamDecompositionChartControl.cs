using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.Specparam;

/// <summary>Dual-panel FOOOF/specparam plot: (top) PSD + 1/f + Gaussians, (bottom) flattened periodic spectrum.</summary>
public sealed class SpecparamDecompositionChartControl : FrameworkElement
{
    private const double LeftMargin = 52;
    private const double RightMargin = 16;
    private const double TopMargin = 22;
    private const double PanelGap = 28;
    private const double BottomMargin = 28;
    private const double PeakLabelCurveGap = 8;

    private Point? _hoverPoint;

    public static readonly DependencyProperty FreqsHzProperty = DependencyProperty.Register(
        nameof(FreqsHz), typeof(IReadOnlyList<double>), typeof(SpecparamDecompositionChartControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ChannelResultProperty = DependencyProperty.Register(
        nameof(ChannelResult), typeof(SpecparamChannelResultDto), typeof(SpecparamDecompositionChartControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty UseLogFrequencyAxisProperty = DependencyProperty.Register(
        nameof(UseLogFrequencyAxis), typeof(bool), typeof(SpecparamDecompositionChartControl),
        new FrameworkPropertyMetadata(false, FrameworkPropertyMetadataOptions.AffectsRender));

    public IReadOnlyList<double>? FreqsHz
    {
        get => (IReadOnlyList<double>?)GetValue(FreqsHzProperty);
        set => SetValue(FreqsHzProperty, value);
    }

    public SpecparamChannelResultDto? ChannelResult
    {
        get => (SpecparamChannelResultDto?)GetValue(ChannelResultProperty);
        set => SetValue(ChannelResultProperty, value);
    }

    public bool UseLogFrequencyAxis
    {
        get => (bool)GetValue(UseLogFrequencyAxisProperty);
        set => SetValue(UseLogFrequencyAxisProperty, value);
    }

    public SpecparamDecompositionChartControl()
    {
        ClipToBounds = true;
        MouseMove += (_, e) => { _hoverPoint = e.GetPosition(this); InvalidateVisual(); };
        MouseLeave += (_, _) => { _hoverPoint = null; InvalidateVisual(); };
    }

    private (Rect TopRect, Rect BottomRect) ComputeRects()
    {
        var w = Math.Max(80, ActualWidth - LeftMargin - RightMargin);
        var availH = Math.Max(120, ActualHeight - TopMargin - PanelGap - BottomMargin);
        var topH = Math.Round(availH * 0.62);
        var botH = Math.Max(48, availH - topH);
        return (
            new Rect(LeftMargin, TopMargin, w, topH),
            new Rect(LeftMargin, TopMargin + topH + PanelGap, w, botH)
        );
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 160 || ActualHeight < 180) return;

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var (topRect, botRect) = ComputeRects();
        var freqs = FreqsHz;
        var ch = ChannelResult;

        dc.DrawRectangle(Brush("#FFFFFF"), Pen("#E2E8F0", 1.0), topRect);
        dc.DrawRectangle(Brush("#FFFFFF"), Pen("#E2E8F0", 1.0), botRect);

        if (freqs is null || freqs.Count < 2 || ch is null || !ch.Success || ch.OriginalLog10.Count != freqs.Count)
        {
            var msg = ch is { Success: false } ? $"通道 {ch.Channel} 拟合失败 ({ch.Reason})" : "打开面板或点击「重新拟合」后展示 FOOOF 频谱分解";
            DrawText(dc, msg, topRect.X + 14, topRect.Y + topRect.Height / 2 - 8, 11.5, "#64748B", dpi);
            return;
        }

        var fMin = Math.Max(0.1, freqs[0]);
        var fMax = Math.Max(fMin + 1.0, freqs[^1]);

        var (topMinY, topMaxY) = ComputeYRange(ch.OriginalLog10, ch.ModeledLog10, ch.AperiodicLog10);
        var (botMinY, botMaxY) = ComputeYRange(ch.FlattenedLog10, [0.0]);
        botMinY = Math.Min(botMinY, -0.05);

        // Gridlines & Legend
        DrawHorizontalGrid(dc, topRect, topMinY, topMaxY, dpi);
        DrawHorizontalGrid(dc, botRect, botMinY, botMaxY, dpi);
        DrawFrequencyTicks(dc, topRect, fMin, fMax, drawLabels: false, dpi);
        DrawFrequencyTicks(dc, botRect, fMin, fMax, drawLabels: true, dpi);
        DrawLegend(dc, topRect, dpi);

        // Top Panel: Gaussian Fills + Aperiodic Dashed + Original + Full Model
        dc.PushClip(new RectangleGeometry(topRect));
        foreach (var pk in ch.Peaks)
        {
            if (pk.CurveLog10.Count != freqs.Count) continue;
            DrawGaussianFill(dc, topRect, freqs, ch.AperiodicLog10, pk.CurveLog10, pk.ColorHex, fMin, fMax, topMinY, topMaxY, isFlattened: false);
        }
        DrawPolyline(dc, topRect, freqs, ch.AperiodicLog10, fMin, fMax, topMinY, topMaxY, "#475569", 1.5, dashed: true);
        DrawPolyline(dc, topRect, freqs, ch.OriginalLog10, fMin, fMax, topMinY, topMaxY, "#2563EB", 1.8, dashed: false);
        DrawPolyline(dc, topRect, freqs, ch.ModeledLog10, fMin, fMax, topMinY, topMaxY, "#DC2626", 1.6, dashed: false);

        DrawPeakLabels(dc, topRect, freqs, ch, fMin, fMax, topMinY, topMaxY, dpi);
        dc.Pop();

        // Bottom Panel: Flattened Spectrum + Periodic Fit Sum (Model - Aperiodic)
        dc.PushClip(new RectangleGeometry(botRect));
        var zeroY = MapY(0.0, botRect, botMinY, botMaxY);
        var zeroPen = new Pen(Brush("#94A3B8"), 1.0) { DashStyle = DashStyles.Dash };
        dc.DrawLine(zeroPen, new Point(botRect.X, zeroY), new Point(botRect.Right, zeroY));
        foreach (var pk in ch.Peaks)
        {
            if (pk.CurveLog10.Count != freqs.Count) continue;
            DrawGaussianFill(dc, botRect, freqs, ch.AperiodicLog10, pk.CurveLog10, pk.ColorHex, fMin, fMax, botMinY, botMaxY, isFlattened: true);
        }
        if (ch.ModeledLog10.Count == freqs.Count && ch.AperiodicLog10.Count == freqs.Count)
        {
            var periodicFit = new double[freqs.Count];
            for (var i = 0; i < freqs.Count; i++) periodicFit[i] = ch.ModeledLog10[i] - ch.AperiodicLog10[i];
            DrawPolyline(dc, botRect, freqs, periodicFit, fMin, fMax, botMinY, botMaxY, "#DC2626", 1.3, dashed: false);
        }
        DrawPolyline(dc, botRect, freqs, ch.FlattenedLog10, fMin, fMax, botMinY, botMaxY, "#0F172A", 1.5, dashed: false);
        dc.Pop();

        DrawText(dc, "去非周期背景谱 (Flattened) · 红线为周期拟合总和", botRect.X, botRect.Y - 16, 10.5, "#334155", dpi, FontWeights.SemiBold);
        DrawText(dc, "log10(µV²/Hz)", 4, topRect.Y + topRect.Height / 2 - 7, 9.5, "#64748B", dpi);
        DrawText(dc, "Δ log10", 12, botRect.Y + botRect.Height / 2 - 7, 9.5, "#64748B", dpi);
        DrawText(dc, UseLogFrequencyAxis ? "频率 (Hz · 对数轴)" : "频率 (Hz)", botRect.X + botRect.Width / 2 - 36, botRect.Bottom + 13, 9.5, "#64748B", dpi);

        if (_hoverPoint is { } hp && (topRect.Contains(hp) || botRect.Contains(hp)))
            DrawHoverOverlay(dc, topRect, botRect, hp, freqs, ch, fMin, fMax, dpi);
    }

    private double MapX(double freqHz, Rect rect, double fMin, double fMax)
    {
        double ratio;
        if (UseLogFrequencyAxis)
        {
            var lMin = Math.Log10(Math.Max(0.1, fMin));
            var lMax = Math.Log10(Math.Max(fMin + 0.1, fMax));
            ratio = (Math.Log10(Math.Max(0.1, freqHz)) - lMin) / Math.Max(1e-9, lMax - lMin);
        }
        else
        {
            ratio = (freqHz - fMin) / Math.Max(1e-9, fMax - fMin);
        }
        return rect.X + Math.Clamp(ratio, 0.0, 1.0) * rect.Width;
    }

    private static double MapY(double value, Rect rect, double minY, double maxY)
    {
        var ratio = (value - minY) / Math.Max(1e-9, maxY - minY);
        return rect.Bottom - Math.Clamp(ratio, 0.0, 1.0) * rect.Height;
    }

    private void DrawGaussianFill(
        DrawingContext dc, Rect rect, IReadOnlyList<double> freqs, IReadOnlyList<double> ap, IReadOnlyList<double> gauss,
        string colorHex, double fMin, double fMax, double minY, double maxY, bool isFlattened)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            var firstBase = isFlattened ? 0.0 : ap[0];
            ctx.BeginFigure(new Point(MapX(freqs[0], rect, fMin, fMax), MapY(firstBase, rect, minY, maxY)), true, true);
            for (var i = 0; i < freqs.Count; i++)
            {
                var topVal = (isFlattened ? 0.0 : ap[i]) + gauss[i];
                ctx.LineTo(new Point(MapX(freqs[i], rect, fMin, fMax), MapY(topVal, rect, minY, maxY)), false, false);
            }
            for (var i = freqs.Count - 1; i >= 0; i--)
            {
                var baseVal = isFlattened ? 0.0 : ap[i];
                ctx.LineTo(new Point(MapX(freqs[i], rect, fMin, fMax), MapY(baseVal, rect, minY, maxY)), false, false);
            }
        }
        geo.Freeze();
        var color = ParseColor(colorHex);
        color.A = 70;
        dc.DrawGeometry(new SolidColorBrush(color), null, geo);
    }

    private void DrawPolyline(
        DrawingContext dc, Rect rect, IReadOnlyList<double> freqs, IReadOnlyList<double> values,
        double fMin, double fMax, double minY, double maxY, string hex, double thickness, bool dashed)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            for (var i = 0; i < freqs.Count; i++)
            {
                var pt = new Point(MapX(freqs[i], rect, fMin, fMax), MapY(values[i], rect, minY, maxY));
                if (i == 0) ctx.BeginFigure(pt, false, false);
                else ctx.LineTo(pt, true, false);
            }
        }
        geo.Freeze();
        var pen = new Pen(Brush(hex), thickness);
        if (dashed) pen.DashStyle = DashStyles.Dash;
        pen.Freeze();
        dc.DrawGeometry(null, pen, geo);
    }

    private void DrawHorizontalGrid(DrawingContext dc, Rect rect, double minY, double maxY, double dpi)
    {
        var gridPen = Pen("#F1F5F9", 1.0);
        for (var i = 0; i <= 3; i++)
        {
            var val = minY + (maxY - minY) * i / 3.0;
            var y = MapY(val, rect, minY, maxY);
            dc.DrawLine(gridPen, new Point(rect.X, y), new Point(rect.Right, y));
            DrawText(dc, $"{val:F1}", rect.X - 28, y - 6, 9.0, "#64748B", dpi);
        }
    }

    private void DrawFrequencyTicks(DrawingContext dc, Rect rect, double fMin, double fMax, bool drawLabels, double dpi)
    {
        double[] candidates = [1, 2, 4, 8, 10, 15, 20, 25, 30, 35, 40, 45];
        var gridPen = Pen("#F1F5F9", 1.0);
        foreach (var f in candidates)
        {
            if (f < fMin - 0.01 || f > fMax + 0.01) continue;
            var x = MapX(f, rect, fMin, fMax);
            dc.DrawLine(gridPen, new Point(x, rect.Y), new Point(x, rect.Bottom));
            if (drawLabels)
                DrawText(dc, $"{f:F0}", x - 6, rect.Bottom + 2, 9.0, "#64748B", dpi);
        }
    }

    private static void DrawLegend(DrawingContext dc, Rect topRect, double dpi)
    {
        DrawText(dc, "— 观测 PSD   — 全模型拟合   -- 1/f 非周期背景   ■ 高斯周期峰",
            topRect.X, topRect.Y - 17, 10.5, "#334155", dpi, FontWeights.SemiBold);
    }

    private void DrawHoverOverlay(
        DrawingContext dc, Rect topRect, Rect botRect, Point hp,
        IReadOnlyList<double> freqs, SpecparamChannelResultDto ch, double fMin, double fMax, double dpi)
    {
        var activeRect = topRect.Contains(hp) ? topRect : botRect;
        var ratio = Math.Clamp((hp.X - activeRect.X) / Math.Max(1.0, activeRect.Width), 0.0, 1.0);
        double targetFreq;
        if (UseLogFrequencyAxis)
        {
            var lMin = Math.Log10(Math.Max(0.1, fMin));
            var lMax = Math.Log10(Math.Max(fMin + 0.1, fMax));
            targetFreq = Math.Pow(10.0, lMin + ratio * (lMax - lMin));
        }
        else
        {
            targetFreq = fMin + ratio * (fMax - fMin);
        }
        var idx = NearestIndex(freqs, targetFreq);
        var cx = MapX(freqs[idx], topRect, fMin, fMax);
        var linePen = new Pen(Brush("#94A3B8"), 1.0) { DashStyle = DashStyles.Dot };
        dc.DrawLine(linePen, new Point(cx, topRect.Y), new Point(cx, topRect.Bottom));
        dc.DrawLine(linePen, new Point(cx, botRect.Y), new Point(cx, botRect.Bottom));

        var tip = $"{freqs[idx]:F1} Hz · 观测 {ch.OriginalLog10[idx]:F2} · 1/f {ch.AperiodicLog10[idx]:F2} · 周期残差 {ch.FlattenedLog10[idx]:+0.00;-0.00;0.00}";
        var ft = new FormattedText(tip, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), 10, Brush("#0F172A"), dpi);
        var box = LayoutHoverLabel(topRect, cx, ft);
        if (box.IsEmpty) return;
        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(238, 255, 255, 255)), Pen("#94A3B8", 1.0), box, 4, 4);
        dc.DrawText(ft, new Point(box.X + 6, box.Y + 3));
    }

    internal static Rect LayoutHoverLabel(Rect plot, double cursorX, FormattedText text)
    {
        // Allow 4 DIP on each side of the box and 6 DIP of horizontal padding.
        var available = plot.Width - 20;
        if (available <= 0) return Rect.Empty;
        if (text.Width > available) text.MaxTextWidth = available;
        var width = text.Width + 12;
        var height = text.Height + 6;
        var left = plot.Left + 4;
        var right = plot.Right - width - 4;
        if (right < left || height + 8 > plot.Height) return Rect.Empty;
        return new Rect(Math.Clamp(cursorX + 8, left, right), plot.Top + 4, width, height);
    }

    private void DrawPeakLabels(
        DrawingContext dc, Rect rect, IReadOnlyList<double> freqs, SpecparamChannelResultDto channel,
        double fMin, double fMax, double minY, double maxY, double dpi)
    {
        var binWidthHz = freqs.Count > 1 ? freqs[1] - freqs[0] : 0.0;
        foreach (var peak in channel.Peaks)
        {
            var tag = $"{peak.Band[..1]} {peak.CenterFreqHz:F1}Hz";
            var text = new FormattedText(tag, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal),
                9.5, Brush(peak.ColorHex), dpi);
            var idx = NearestIndex(freqs, peak.CenterFreqHz);
            var halfWidthHz = Math.Max(binWidthHz, peak.BandwidthHz * 0.5);
            var localMax = Math.Max(channel.OriginalLog10[idx], channel.ModeledLog10[idx]);
            for (var i = 0; i < freqs.Count; i++)
            {
                if (Math.Abs(freqs[i] - peak.CenterFreqHz) > halfWidthHz) continue;
                localMax = Math.Max(localMax, channel.OriginalLog10[i]);
                localMax = Math.Max(localMax, channel.ModeledLog10[i]);
            }

            var width = text.Width + 8;
            var height = text.Height + 4;
            if (width + 4 > rect.Width || height + 4 > rect.Height) continue;
            var centerX = MapX(peak.CenterFreqHz, rect, fMin, fMax);
            var x = Math.Clamp(centerX - width * 0.5, rect.X + 2, rect.Right - width - 2);
            var curveY = MapY(localMax, rect, minY, maxY);
            var y = Math.Clamp(curveY - height - PeakLabelCurveGap, rect.Y + 2, rect.Bottom - height - 2);
            var bounds = new Rect(x, y, width, height);
            var background = new SolidColorBrush(Color.FromArgb(238, 255, 255, 255));
            background.Freeze();
            var outline = Pen(peak.ColorHex, 0.8);
            outline.Freeze();
            dc.DrawRoundedRectangle(background, outline, bounds, 3, 3);
            dc.DrawText(text, new Point(bounds.X + 4, bounds.Y + 2));
        }
    }

    private static (double MinY, double MaxY) ComputeYRange(params IReadOnlyList<double>[] series)
    {
        var min = double.PositiveInfinity;
        var max = double.NegativeInfinity;
        foreach (var s in series)
        {
            foreach (var v in s)
            {
                if (!double.IsFinite(v)) continue;
                if (v < min) min = v;
                if (v > max) max = v;
            }
        }
        if (!double.IsFinite(min) || !double.IsFinite(max)) return (-2.0, 2.0);
        var pad = Math.Max(0.15, (max - min) * 0.12);
        return (min - pad, max + pad);
    }

    private static int NearestIndex(IReadOnlyList<double> freqs, double target)
    {
        var bestIdx = 0;
        var bestDist = double.PositiveInfinity;
        for (var i = 0; i < freqs.Count; i++)
        {
            var d = Math.Abs(freqs[i] - target);
            if (d < bestDist) { bestDist = d; bestIdx = i; }
        }
        return bestIdx;
    }

    private static Color ParseColor(string hex)
    {
        try
        {
            if (ColorConverter.ConvertFromString(hex) is Color c) return c;
        }
        catch (FormatException) { }
        return Color.FromRgb(245, 158, 11);
    }

    private static Brush Brush(string hex) => new SolidColorBrush(ParseColor(hex));
    private static Pen Pen(string hex, double thickness) => new(Brush(hex), thickness);

    private static void DrawText(
        DrawingContext dc, string text, double x, double y, double size, string hex, double dpi, FontWeight? weight = null)
    {
        var ft = new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, weight ?? FontWeights.Normal, FontStretches.Normal),
            size, Brush(hex), dpi);
        dc.DrawText(ft, new Point(x, y));
    }
}
