using System.Collections;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using SciChart.Charting.ChartModifiers;
using SciChart.Charting.Model.DataSeries;
using SciChart.Charting.Visuals;
using SciChart.Charting.Visuals.Axes;
using SciChart.Charting.Visuals.PointMarkers;
using SciChart.Charting.Visuals.RenderableSeries;
using SciChart.Data.Model;

namespace BrainPlatform.Desktop.Modules.Algorithms.Views.Iapf;

public partial class IapfTrendChart : UserControl
{
    private readonly SciChartSurface surface = new();
    private readonly NumericAxis xAxis = new()
    {
        AxisTitle = "记录时间（s）",
        AutoRange = AutoRange.Never,
        DrawMajorBands = false,
        DrawMinorGridLines = false,
        FontSize = 12,
    };
    private readonly NumericAxis yAxis = new()
    {
        AxisAlignment = AxisAlignment.Left,
        AxisTitle = "IAPF（Hz）",
        AutoRange = AutoRange.Never,
        VisibleRange = new DoubleRange(8, 13),
        GrowBy = new DoubleRange(0.12, 0.12),
        DrawMajorBands = false,
        DrawMinorGridLines = false,
        FontSize = 12,
    };
    private readonly XyDataSeries<double, double> values = new() { SeriesName = "IAPF（Hz）" };
    private readonly IncrementalTrendSeries<IapfResultPoint> trend;

    public static readonly DependencyProperty PointsProperty = DependencyProperty.Register(
        nameof(Points), typeof(IEnumerable), typeof(IapfTrendChart), new PropertyMetadata(null, OnDataChanged));
    public static readonly DependencyProperty StartSecondsProperty = DependencyProperty.Register(
        nameof(StartSeconds), typeof(double), typeof(IapfTrendChart), new PropertyMetadata(0d, OnDataChanged));
    public static readonly DependencyProperty EndSecondsProperty = DependencyProperty.Register(
        nameof(EndSeconds), typeof(double), typeof(IapfTrendChart), new PropertyMetadata(1d, OnDataChanged));

    public IEnumerable? Points { get => (IEnumerable?)GetValue(PointsProperty); set => SetValue(PointsProperty, value); }
    public double StartSeconds { get => (double)GetValue(StartSecondsProperty); set => SetValue(StartSecondsProperty, value); }
    public double EndSeconds { get => (double)GetValue(EndSecondsProperty); set => SetValue(EndSecondsProperty, value); }

    public IapfTrendChart()
    {
        InitializeComponent();
        trend = new(values, point => (point.TimeSeconds, point.HasValue ? point.ValueHz!.Value : double.NaN));
        Shared.ScalarTrendChartStyle.ApplySurfaceChrome(surface);
        Shared.ScalarTrendChartStyle.ApplyAxisStyle(xAxis);
        Shared.ScalarTrendChartStyle.ApplyAxisStyle(yAxis);
        surface.XAxes.Add(xAxis);
        RecordingTimeAxisPresentation.SetAxis(this, xAxis);
        surface.YAxes.Add(yAxis);
        surface.RenderableSeries.Add(new FastLineRenderableSeries
        {
            DataSeries = values,
            Stroke = Color.FromRgb(22, 119, 155),
            StrokeThickness = 2,
            DrawNaNAs = LineDrawMode.Gaps,
            PointMarker = new EllipsePointMarker { Width = 7, Height = 7, Fill = Color.FromRgb(22, 119, 155) },
        });
        surface.ChartModifier = new RolloverModifier
        {
            IsEnabled = true,
            DrawVerticalLine = true,
            ShowTooltipOn = ShowTooltipOptions.MouseOver,
        };
        ((Grid)Content).Children.Insert(0, surface);
        UpdateSeries();
    }

    private static void OnDataChanged(DependencyObject sender, DependencyPropertyChangedEventArgs args) =>
        ((IapfTrendChart)sender).UpdateSeries();

    private void UpdateSeries()
    {
        var points = Points?.Cast<IapfResultPoint>().ToArray() ?? [];
        trend.Update(points);
        xAxis.VisibleRange = new DoubleRange(StartSeconds, Math.Max(StartSeconds + 1, EndSeconds));
        EmptyState.Visibility = points.Any(point => point.HasValue) ? Visibility.Collapsed : Visibility.Visible;
    }
}
