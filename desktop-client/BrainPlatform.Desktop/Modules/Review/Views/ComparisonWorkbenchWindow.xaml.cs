using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Comparison;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class ComparisonWorkbenchWindow : Window
{
    private readonly ComparisonWorkbenchViewModel viewModel;

    public ComparisonWorkbenchWindow(ComparisonWorkbenchViewModel viewModel)
    {
        this.viewModel = viewModel;
        DataContext = viewModel;
        viewModel.SelectedMetricTab = "psd";
        InitializeComponent();
        viewModel.PropertyChanged += RefreshPlot;
        Closed += (_, _) => viewModel.PropertyChanged -= RefreshPlot;
        RefreshPlot(null, new(nameof(viewModel.ComputeResponse)));
    }

    private object? plottedMetric;
    private void RefreshPlot(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName is not (nameof(viewModel.ComputeResponse) or nameof(viewModel.SelectedMetricTab))) return;
        var metric = viewModel.ComputeResponse?.Metrics.FirstOrDefault(m => m.Metric == viewModel.SelectedMetricTab);
        if (ReferenceEquals(metric, plottedMetric)) return;
        plottedMetric = metric;
        Plot.Content = null;
        if (metric is null || metric.Status == "blocked") return;
        try { Plot.Content = ComparisonPlots.Create(metric); }
        catch (Exception error) { Plot.Content = new TextBlock { Text = $"无法绘制对比图 · {error.Message}" }; }
    }

    private void OnClearAClick(object sender, RoutedEventArgs e) => viewModel.ClearSideA();
    private void OnClearBClick(object sender, RoutedEventArgs e) => viewModel.ClearSideB();
    private void OnSwapClick(object sender, RoutedEventArgs e) => viewModel.SwapSides();
    private async void OnPreviewClick(object sender, RoutedEventArgs e) => await viewModel.RunPreviewAsync();
    private async void OnComputeClick(object sender, RoutedEventArgs e) => await viewModel.RunComputeAsync();
    private void OnAddAToMultiClick(object sender, RoutedEventArgs e) => viewModel.AddCurrentSideAToMultiWindow();
    private void OnAddBToMultiClick(object sender, RoutedEventArgs e) => viewModel.AddCurrentSideBToMultiWindow();
    private void OnClearMultiClick(object sender, RoutedEventArgs e) => viewModel.ClearMultiWindows();
    private async void OnComputeMultiClick(object sender, RoutedEventArgs e) => await viewModel.RunMultiWindowComputeAsync();

    private void OnMetricTabChecked(object sender, RoutedEventArgs e)
    {
        if (sender is RadioButton { Tag: string tag })
            viewModel.SelectedMetricTab = tag;
    }

    private void OnExportClick(object sender, RoutedEventArgs e)
    {
        if (viewModel.ComputeResponse is not { } resp) return;
        var dialog = new SaveFileDialog
        {
            Title = "导出 A/B 对比长表 (CSV + JSON 侧车)",
            Filter = "CSV 文件 (*.csv)|*.csv",
            FileName = $"eeg_comparison_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog() != true || !ReferenceEquals(resp, viewModel.ComputeResponse)) return;

        File.WriteAllText(dialog.FileName, resp.CsvContent, new UTF8Encoding(false));
        File.WriteAllText(dialog.FileName + ".provenance.json", resp.SidecarJson, new UTF8Encoding(false));
    }
}
