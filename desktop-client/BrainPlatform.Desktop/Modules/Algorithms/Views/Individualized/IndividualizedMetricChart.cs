using System.Collections;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using SciChart.Charting.ChartModifiers;
using SciChart.Charting.Model.DataSeries;
using SciChart.Charting.Visuals;
using SciChart.Charting.Visuals.Annotations;
using SciChart.Charting.Visuals.Axes;
using SciChart.Charting.Visuals.RenderableSeries;
using SciChart.Data.Model;

namespace BrainPlatform.Desktop.Modules.Algorithms.Views.Individualized;

public sealed class IndividualizedMetricChart : UserControl
{
    private readonly SciChartSurface surface = new();
    private readonly NumericAxis xAxis = new() { AxisTitle = "记录时间（s）", AutoRange = AutoRange.Never };
    private readonly NumericAxis yAxis = new() { AxisAlignment = AxisAlignment.Left, AutoRange = AutoRange.Always };
    private readonly VerticalLineAnnotation cursorAnnotation = new()
    {
        Stroke = new SolidColorBrush(Color.FromRgb(15, 118, 110)),
        StrokeThickness = 1.5,
        StrokeDashArray = new DoubleCollection([4, 3]),
        IsEditable = false,
        IsHitTestVisible = false,
        IsHidden = true,
    };
    private readonly Dictionary<string, FastLineRenderableSeries> lineSeriesByKey = new(StringComparer.Ordinal);
    private double visibleMinX;
    private double visibleMaxX;
    private bool hasValidRange;

    public static readonly DependencyProperty PointsProperty = DependencyProperty.Register(nameof(Points), typeof(IEnumerable),
        typeof(IndividualizedMetricChart), new PropertyMetadata(null, OnChanged));
    public static readonly DependencyProperty AlgorithmIdProperty = DependencyProperty.Register(nameof(AlgorithmId), typeof(string),
        typeof(IndividualizedMetricChart), new PropertyMetadata("meditation_feedback", OnChanged));
    public static readonly DependencyProperty CursorSecondsProperty = DependencyProperty.Register(nameof(CursorSeconds), typeof(double?),
        typeof(IndividualizedMetricChart), new PropertyMetadata(null, OnCursorChanged));
    public static readonly DependencyProperty VisibleSeriesProperty = DependencyProperty.Register(nameof(VisibleSeries), typeof(IEnumerable),
        typeof(IndividualizedMetricChart), new PropertyMetadata(null, OnVisibilityChanged));

    public IEnumerable? Points { get => (IEnumerable?)GetValue(PointsProperty); set => SetValue(PointsProperty, value); }
    public string AlgorithmId { get => (string)GetValue(AlgorithmIdProperty); set => SetValue(AlgorithmIdProperty, value); }
    public double? CursorSeconds { get => (double?)GetValue(CursorSecondsProperty); set => SetValue(CursorSecondsProperty, value); }
    public IEnumerable? VisibleSeries { get => (IEnumerable?)GetValue(VisibleSeriesProperty); set => SetValue(VisibleSeriesProperty, value); }

    public IndividualizedMetricChart()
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

    private static void OnChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) => ((IndividualizedMetricChart)target).Render();
    private static void OnCursorChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) => ((IndividualizedMetricChart)target).UpdateCursorAnnotation();
    private static void OnVisibilityChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) => ((IndividualizedMetricChart)target).ApplySeriesVisibility();

    private void ApplySeriesVisibility()
    {
        var visible = VisibleSeries?.Cast<object>().Select(item => item?.ToString()).Where(s => !string.IsNullOrEmpty(s))
            .ToHashSet(StringComparer.Ordinal!);
        foreach (var (key, line) in lineSeriesByKey)
            line.IsVisible = visible is null || visible.Contains(key);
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
        var points = Points?.Cast<IndividualizedMetricPoint>().ToArray() ?? [];
        if (!IndividualizedMetricProjection.Fields.TryGetValue(AlgorithmId, out var fields)) return;
        var firstValid = Array.FindIndex(points, point => fields.Any(field => point.Values.TryGetValue(field, out var v) && v is double d && double.IsFinite(d)));
        var lastValid = firstValid < 0 ? -1 : Array.FindLastIndex(points, point => fields.Any(field => point.Values.TryGetValue(field, out var v) && v is double d && double.IsFinite(d)));
        var colors = new[] { Color.FromRgb(37, 99, 235), Color.FromRgb(22, 163, 74), Color.FromRgb(234, 88, 12), Color.FromRgb(124, 58, 237) };
        using (surface.SuspendUpdates())
        {
            surface.RenderableSeries.Clear();
            lineSeriesByKey.Clear();
            var score = AlgorithmId == "meditation_feedback";
            yAxis.AxisTitle = score ? "分数（0–100）" : "功率比（ratio）";
            yAxis.AutoRange = score ? AutoRange.Never : AutoRange.Always;
            yAxis.GrowBy = score ? new DoubleRange(0, 0) : new DoubleRange(0.12, 0.12);
            if (score) yAxis.VisibleRange = new DoubleRange(0, 100);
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
            for (var index = 0; index < fields.Length; index++)
            {
                var field = fields[index];
                var series = new XyDataSeries<double, double> { SeriesName = IndividualizedMetricProjection.Label(field) };
                IndividualizedMetricPoint? previous = null;
                for (var p = firstValid; p <= lastValid; p++)
                {
                    var point = points[p];
                    if (previous is not null && (point.Epoch != previous.Epoch || point.EndSeconds - previous.EndSeconds > 1.01))
                        series.Append((previous.EndSeconds + point.EndSeconds) / 2, double.NaN);
                    series.Append(point.EndSeconds, point.Values[field] ?? double.NaN);
                    previous = point;
                }
                var line = new FastLineRenderableSeries { DataSeries = series, Stroke = colors[index], StrokeThickness = 2, DrawNaNAs = LineDrawMode.Gaps };
                lineSeriesByKey[field] = line;
                surface.RenderableSeries.Add(line);
            }
            ApplySeriesVisibility();
        }
        UpdateCursorAnnotation();
    }
}
