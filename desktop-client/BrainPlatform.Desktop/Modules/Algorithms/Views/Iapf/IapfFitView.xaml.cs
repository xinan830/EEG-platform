using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;
using SciChart.Charting.Model.DataSeries;
using SciChart.Charting.Visuals;
using SciChart.Charting.Visuals.Annotations;
using SciChart.Charting.Visuals.Axes;
using SciChart.Charting.Visuals.RenderableSeries;
using SciChart.Data.Model;

namespace BrainPlatform.Desktop.Modules.Algorithms.Views.Iapf;

/// <summary>Renders backend arrays in their declared units; no model fitting in WPF.</summary>
public partial class IapfFitView : UserControl
{
    private readonly SciChartSurface spectrum = new();
    private readonly SciChartSurface flattened = new();
    private IapfFitViewModel? model;

    public IapfFitView()
    {
        InitializeComponent();
        Configure(spectrum, "功率谱密度 (log10)", 1);
        Configure(flattened, "去除 1/f 后功率", 3);
        SpectrumHost.Children.Add(spectrum);
        FlattenedHost.Children.Add(flattened);
        Loaded += (_, _) => BindModel();
        DataContextChanged += (_, _) => BindModel();
        Unloaded += (_, _) => UnbindModel();
    }

    private static void Configure(SciChartSurface surface, string units, double minimumHz)
    {
        Shared.ScalarTrendChartStyle.ApplySurfaceChrome(surface);
        var xAxis = new NumericAxis { AxisTitle = "频率（Hz） · Alpha 搜索 7–13",
            VisibleRange = new DoubleRange(minimumHz, 30), AutoRange = AutoRange.Never };
        var yAxis = new NumericAxis { AxisTitle = units, AxisAlignment = AxisAlignment.Left,
            AutoRange = AutoRange.Always, GrowBy = new DoubleRange(.1, .1) };
        Shared.ScalarTrendChartStyle.ApplyAxisStyle(xAxis);
        Shared.ScalarTrendChartStyle.ApplyAxisStyle(yAxis);
        xAxis.FontSize = 10;
        yAxis.FontSize = 10;
        surface.XAxes.Add(xAxis);
        surface.YAxes.Add(yAxis);
    }

    private void BindModel()
    {
        UnbindModel();
        model = DataContext as IapfFitViewModel;
        if (model is not null) model.PropertyChanged += OnModelChanged;
        Render();
    }

    private void UnbindModel()
    {
        if (model is not null) model.PropertyChanged -= OnModelChanged;
        model = null;
    }

    private void OnModelChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(IapfFitViewModel.Result)) Render();
    }

    private void Render()
    {
        spectrum.RenderableSeries.Clear();
        flattened.RenderableSeries.Clear();
        spectrum.Annotations.Clear();
        flattened.Annotations.Clear();
        if (model?.Result is not { Status: "available" } fit) return;
        AddCurve(spectrum, fit, "observed_frequency_hz", "observed_log10_psd", Color.FromRgb(37, 99, 235), 2);
        AddCurve(spectrum, fit, "fit_frequency_hz", "model_fit_log10", Color.FromRgb(100, 116, 139), 2);
        AddCurve(spectrum, fit, "fit_frequency_hz", "aperiodic_fit_log10", Color.FromRgb(148, 163, 184), 1, [4, 3]);
        AddCurve(flattened, fit, "fit_frequency_hz", "flattened_log10_psd", Color.FromRgb(37, 99, 235), 2);
        flattened.Annotations.Add(new HorizontalLineAnnotation
            { Y1 = 0d, Stroke = Brushes.SlateGray, StrokeThickness = 1, StrokeDashArray = [2, 2] });
        var peakBrush = new SolidColorBrush(Color.FromRgb(22, 163, 74));
        peakBrush.Freeze();
        var cogBrush = new SolidColorBrush(Color.FromRgb(217, 119, 6));
        cogBrush.Freeze();
        foreach (var surface in new[] { spectrum, flattened })
        {
            foreach (var boundary in new[] { 7d, 13d })
                surface.Annotations.Add(new VerticalLineAnnotation { X1 = boundary, Stroke = Brushes.LightGray, StrokeThickness = 1 });
            if (fit.Metadata?.PeakHz is double peak && double.IsFinite(peak))
                surface.Annotations.Add(CreateMarkerLine(peak, peakBrush, 1.8, $"峰值 {peak:0.00} Hz", LabelPlacement.TopRight));
            if (fit.Metadata?.CogHz is double cog && double.IsFinite(cog))
                surface.Annotations.Add(CreateMarkerLine(cog, cogBrush, 1.6, $"重心 {cog:0.00} Hz", LabelPlacement.BottomLeft));
        }
    }

    private static VerticalLineAnnotation CreateMarkerLine(double x, Brush stroke, double thickness, string label, LabelPlacement placement)
    {
        var line = new VerticalLineAnnotation
        {
            X1 = x, Stroke = stroke, StrokeThickness = thickness, StrokeDashArray = [4, 3], IsEditable = false, ShowLabel = false,
        };
        line.AnnotationLabels.Add(new AnnotationLabel
        {
            Text = label, LabelPlacement = placement, Foreground = stroke, Background = Brushes.Transparent,
            FontSize = 11, FontWeight = FontWeights.SemiBold, Padding = new Thickness(4, 2, 4, 2),
        });
        return line;
    }

    private static void AddCurve(SciChartSurface surface, IapfFitResponse fit, string axis, string name, Color color,
        int thickness = 2, double[]? dashArray = null)
    {
        if (!fit.Axes.TryGetValue(axis, out var x) || !fit.Arrays.TryGetValue(name, out var y)) return;
        var data = new XyDataSeries<double, double> { SeriesName = name };
        data.Append(x, y);
        var series = new FastLineRenderableSeries { DataSeries = data, Stroke = color, StrokeThickness = thickness };
        if (dashArray is not null) series.StrokeDashArray = dashArray;
        surface.RenderableSeries.Add(series);
    }
}
