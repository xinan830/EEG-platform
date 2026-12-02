using System.Collections;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using SciChart.Charting.ChartModifiers;
using SciChart.Charting.Model.DataSeries;
using SciChart.Charting.Visuals;
using SciChart.Charting.Visuals.Annotations;
using SciChart.Charting.Visuals.Axes;
using SciChart.Charting.Visuals.RenderableSeries;
using SciChart.Data.Model;

namespace BrainPlatform.Desktop.Modules.Algorithms.Views.CorticalHai;

/// <summary>Separate axes for dimensionless exponent and log10 HAI, using returned values only.</summary>
public sealed class CorticalHaiTrendChart : UserControl
{
    private readonly SciChartSurface surface = new();
    private readonly NumericAxis xAxis = new() { AxisTitle = "记录时间（s）", AutoRange = AutoRange.Never };
    private readonly NumericAxis yAxis = new() { AxisAlignment = AxisAlignment.Left, AutoRange = AutoRange.Always, GrowBy = new DoubleRange(0.12, 0.12) };
    private readonly VerticalLineAnnotation cursorAnnotation = new()
    {
        Stroke = new SolidColorBrush(Color.FromRgb(15, 118, 110)),
        StrokeThickness = 1.5,
        StrokeDashArray = new DoubleCollection([4, 3]),
        IsEditable = false,
        IsHitTestVisible = false,
        IsHidden = true,
    };
    private readonly Dictionary<string, FastLineRenderableSeries> lineSeriesByRole = new(StringComparer.Ordinal);
    private double visibleMinX;
    private double visibleMaxX;
    private bool hasValidRange;

    public static readonly DependencyProperty PointsProperty = DependencyProperty.Register(nameof(Points),
        typeof(IEnumerable), typeof(CorticalHaiTrendChart), new PropertyMetadata(null, OnChanged));
    public static readonly DependencyProperty IsHaiProperty = DependencyProperty.Register(nameof(IsHai),
        typeof(bool), typeof(CorticalHaiTrendChart), new PropertyMetadata(false, OnChanged));
    public static readonly DependencyProperty CursorSecondsProperty = DependencyProperty.Register(nameof(CursorSeconds),
        typeof(double?), typeof(CorticalHaiTrendChart), new PropertyMetadata(null, OnCursorChanged));
    public static readonly DependencyProperty VisibleSeriesProperty = DependencyProperty.Register(nameof(VisibleSeries),
        typeof(IEnumerable), typeof(CorticalHaiTrendChart), new PropertyMetadata(null, OnVisibilityChanged));

    public IEnumerable? Points { get => (IEnumerable?)GetValue(PointsProperty); set => SetValue(PointsProperty, value); }
    public bool IsHai { get => (bool)GetValue(IsHaiProperty); set => SetValue(IsHaiProperty, value); }
    public double? CursorSeconds { get => (double?)GetValue(CursorSecondsProperty); set => SetValue(CursorSecondsProperty, value); }
    public IEnumerable? VisibleSeries { get => (IEnumerable?)GetValue(VisibleSeriesProperty); set => SetValue(VisibleSeriesProperty, value); }

    public CorticalHaiTrendChart()
    {
        ScalarTrendChartStyle.ApplySurfaceChrome(surface);
        ScalarTrendChartStyle.ApplyAxisStyle(xAxis);
        ScalarTrendChartStyle.ApplyAxisStyle(yAxis);
        RecordingTimeAxisPresentation.SetAxis(this, xAxis);
        surface.XAxes.Add(xAxis);
        surface.YAxes.Add(yAxis);
        surface.Annotations.Add(cursorAnnotation);
        surface.ChartModifier = new RolloverModifier { IsEnabled = true, DrawVerticalLine = true, ShowTooltipOn = ShowTooltipOptions.MouseOver, ReceiveHandledEvents = true };
        Content = surface;
    }

    private static void OnChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) =>
        ((CorticalHaiTrendChart)target).Render();
    private static void OnCursorChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) =>
        ((CorticalHaiTrendChart)target).UpdateCursorAnnotation();
    private static void OnVisibilityChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) =>
        ((CorticalHaiTrendChart)target).ApplySeriesVisibility();

    private void ApplySeriesVisibility()
    {
        var visible = VisibleSeries?.Cast<object>().Select(item => item?.ToString()).Where(s => !string.IsNullOrEmpty(s))
            .ToHashSet(StringComparer.Ordinal!);
        foreach (var (role, line) in lineSeriesByRole)
            line.IsVisible = visible is null || visible.Contains(role);
    }

    private void UpdateCursorAnnotation()
    {
        if (hasValidRange && CursorSeconds is double seconds && double.IsFinite(seconds)
            && seconds >= visibleMinX && seconds <= visibleMaxX)
        {
            cursorAnnotation.X1 = seconds;
            cursorAnnotation.IsHidden = false;
        }
        else cursorAnnotation.IsHidden = true;
    }

    private void Render()
    {
        var points = Points?.Cast<CorticalHaiPoint>().ToArray() ?? [];
        var roles = new[] { "Fz", "Pz", "Oz", "Pz+Oz" };
        var count = IsHai ? 3 : 4;
        bool HasValue(CorticalHaiPoint point)
        {
            var source = IsHai ? point.Hai : point.Exponents;
            for (var i = 0; i < count; i++)
                if (source[i] is double d && double.IsFinite(d)) return true;
            return false;
        }
        var firstValid = Array.FindIndex(points, HasValue);
        var lastValid = firstValid < 0 ? -1 : Array.FindLastIndex(points, HasValue);
        var colors = new[] { Color.FromRgb(37, 99, 235), Color.FromRgb(22, 163, 74), Color.FromRgb(234, 88, 12), Color.FromRgb(124, 58, 237) };
        using (surface.SuspendUpdates())
        {
            surface.RenderableSeries.Clear();
            lineSeriesByRole.Clear();
            yAxis.AxisTitle = IsHai ? "HAI（log10 功率比）" : "1/f 斜率（无量纲）";
            if (firstValid < 0 || lastValid < firstValid)
            {
                hasValidRange = false;
                xAxis.VisibleRange = new DoubleRange(0, 1);
                UpdateCursorAnnotation();
                return;
            }
            visibleMinX = points[firstValid].EndSeconds;
            visibleMaxX = Math.Max(visibleMinX + 1, points[lastValid].EndSeconds);
            hasValidRange = true;
            xAxis.VisibleRange = new DoubleRange(visibleMinX, visibleMaxX);
            for (var index = 0; index < count; index++)
            {
                var series = new XyDataSeries<double, double> { SeriesName = roles[index] };
                for (var p = firstValid; p <= lastValid; p++)
                    series.Append(points[p].EndSeconds, (IsHai ? points[p].Hai[index] : points[p].Exponents[index]) ?? double.NaN);
                var line = new FastLineRenderableSeries { DataSeries = series, Stroke = colors[index], StrokeThickness = 2, DrawNaNAs = LineDrawMode.Gaps };
                lineSeriesByRole[roles[index]] = line;
                surface.RenderableSeries.Add(line);
            }
            ApplySeriesVisibility();
        }
        UpdateCursorAnnotation();
    }
}
