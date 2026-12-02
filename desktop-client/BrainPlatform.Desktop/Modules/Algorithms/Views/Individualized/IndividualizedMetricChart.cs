using System.Collections;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using SciChart.Charting.Model.DataSeries;
using SciChart.Charting.Visuals;
using SciChart.Charting.Visuals.Axes;
using SciChart.Charting.Visuals.RenderableSeries;
using SciChart.Data.Model;

namespace BrainPlatform.Desktop.Modules.Algorithms.Views.Individualized;

public sealed class IndividualizedMetricChart : UserControl
{
    private readonly SciChartSurface surface = new();
    public static readonly DependencyProperty PointsProperty = DependencyProperty.Register(nameof(Points), typeof(IEnumerable),
        typeof(IndividualizedMetricChart), new PropertyMetadata(null, OnChanged));
    public static readonly DependencyProperty AlgorithmIdProperty = DependencyProperty.Register(nameof(AlgorithmId), typeof(string),
        typeof(IndividualizedMetricChart), new PropertyMetadata("meditation_feedback", OnChanged));
    public IEnumerable? Points { get => (IEnumerable?)GetValue(PointsProperty); set => SetValue(PointsProperty, value); }
    public string AlgorithmId { get => (string)GetValue(AlgorithmIdProperty); set => SetValue(AlgorithmIdProperty, value); }

    public IndividualizedMetricChart()
    {
        ScalarTrendChartStyle.ApplySurfaceChrome(surface);
        surface.XAxes.Add(new NumericAxis { AxisTitle = "记录时间（s）", AutoRange = AutoRange.Always });
        surface.YAxes.Add(new NumericAxis { AutoRange = AutoRange.Always });
        Content = surface;
    }

    private static void OnChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) => ((IndividualizedMetricChart)target).Render();
    private void Render()
    {
        var points = Points?.Cast<IndividualizedMetricPoint>().ToArray() ?? [];
        if (!IndividualizedMetricProjection.Fields.TryGetValue(AlgorithmId, out var fields)) return;
        var colors = new[] { Colors.SteelBlue, Colors.SeaGreen, Colors.DarkOrange, Colors.MediumPurple };
        using (surface.SuspendUpdates())
        {
            surface.RenderableSeries.Clear();
            var score = AlgorithmId == "meditation_feedback";
            surface.YAxes[0].AxisTitle = score ? "分数（0–100）" : "功率比（ratio）";
            surface.YAxes[0].AutoRange = score ? AutoRange.Never : AutoRange.Always;
            if (score) surface.YAxes[0].VisibleRange = new DoubleRange(0, 100);
            for (var index = 0; index < fields.Length; index++)
            {
                var field = fields[index];
                var series = new XyDataSeries<double, double> { SeriesName = IndividualizedMetricProjection.Label(field) };
                IndividualizedMetricPoint? previous = null;
                foreach (var point in points)
                {
                    if (previous is not null && (point.Epoch != previous.Epoch || point.EndSeconds - previous.EndSeconds > 1.01))
                        series.Append((previous.EndSeconds + point.EndSeconds) / 2, double.NaN);
                    series.Append(point.EndSeconds, point.Values[field] ?? double.NaN);
                    previous = point;
                }
                surface.RenderableSeries.Add(new FastLineRenderableSeries { DataSeries = series, Stroke = colors[index], StrokeThickness = 2 });
            }
        }
    }
}
