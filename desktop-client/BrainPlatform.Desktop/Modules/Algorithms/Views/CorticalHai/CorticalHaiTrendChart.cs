using System.Collections;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using SciChart.Charting.Model.DataSeries;
using SciChart.Charting.Visuals;
using SciChart.Charting.Visuals.Axes;
using SciChart.Charting.Visuals.RenderableSeries;
using SciChart.Data.Model;

namespace BrainPlatform.Desktop.Modules.Algorithms.Views.CorticalHai;

/// <summary>Separate axes for dimensionless exponent and log10 HAI, using returned values only.</summary>
public sealed class CorticalHaiTrendChart : UserControl
{
    private readonly SciChartSurface surface = new();
    public static readonly DependencyProperty PointsProperty = DependencyProperty.Register(nameof(Points),
        typeof(IEnumerable), typeof(CorticalHaiTrendChart), new PropertyMetadata(null, OnChanged));
    public static readonly DependencyProperty IsHaiProperty = DependencyProperty.Register(nameof(IsHai),
        typeof(bool), typeof(CorticalHaiTrendChart), new PropertyMetadata(false, OnChanged));
    public IEnumerable? Points { get => (IEnumerable?)GetValue(PointsProperty); set => SetValue(PointsProperty, value); }
    public bool IsHai { get => (bool)GetValue(IsHaiProperty); set => SetValue(IsHaiProperty, value); }

    public CorticalHaiTrendChart()
    {
        ScalarTrendChartStyle.ApplySurfaceChrome(surface);
        surface.XAxes.Add(new NumericAxis { AxisTitle = "记录时间（s）", AutoRange = AutoRange.Always });
        surface.YAxes.Add(new NumericAxis { AutoRange = AutoRange.Always, GrowBy = new DoubleRange(.1, .1) });
        Content = surface;
    }

    private static void OnChanged(DependencyObject target, DependencyPropertyChangedEventArgs _) =>
        ((CorticalHaiTrendChart)target).Render();

    private void Render()
    {
        var points = Points?.Cast<CorticalHaiPoint>().ToArray() ?? [];
        var roles = new[] { "Fz", "Pz", "Oz", "Pz+Oz" };
        var colors = new[] { Colors.SteelBlue, Colors.SeaGreen, Colors.DarkOrange, Colors.MediumPurple };
        using (surface.SuspendUpdates())
        {
            surface.RenderableSeries.Clear();
            surface.YAxes[0].AxisTitle = IsHai ? "HAI（log10 功率比）" : "1/f exponent（无量纲）";
            for (var index = 0; index < (IsHai ? 3 : 4); index++)
            {
                var series = new XyDataSeries<double, double> { SeriesName = roles[index] };
                foreach (var point in points)
                    series.Append(point.EndSeconds, (IsHai ? point.Hai[index] : point.Exponents[index]) ?? double.NaN);
                surface.RenderableSeries.Add(new FastLineRenderableSeries { DataSeries = series, Stroke = colors[index], StrokeThickness = 2 });
            }
        }
    }
}
