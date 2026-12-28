using System.IO;
using System.Text;
using System.Windows;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SignalQualityCenterWindow : Window
{
    private readonly SignalQualityCenterViewModel viewModel;
    private bool initialAssessStarted;

    public SignalQualityCenterWindow(SignalQualityCenterViewModel viewModel)
    {
        this.viewModel = viewModel;
        DataContext = viewModel;
        InitializeComponent();
        Loaded += OnWindowLoaded;
    }

    private async void OnWindowLoaded(object sender, RoutedEventArgs e)
    {
        if (initialAssessStarted || viewModel.HasResult || viewModel.IsBusy) return;
        initialAssessStarted = true;
        await viewModel.AssessAsync();
    }

    private async void OnAssessClick(object sender, RoutedEventArgs e) => await viewModel.AssessAsync();

    private void OnHeatmapCellClicked(SignalQualityHeatmapCell cell) => viewModel.SelectCell(cell);

    public event Action? ReviewRequested;
    public event Action<double, double>? LinkRequested;

    private void OnCancel(object sender, RoutedEventArgs e) => viewModel.Cancel();
    private void OnTimeline(object sender, RoutedEventArgs e) => Pages.SelectedIndex = 2;
    private void OnReview(object sender, RoutedEventArgs e) => ReviewRequested?.Invoke();
    private void OnSeek(object sender, RoutedEventArgs e)
    {
        if (viewModel.SelectedWindow is { } cell) viewModel.SelectCell(cell);
    }
    private void OnLink(object sender, RoutedEventArgs e)
    {
        viewModel.CheckInputs();
        if (viewModel.CanExport && viewModel.SelectedWindow is { } cell)
            LinkRequested?.Invoke(cell.StartS, cell.EndS);
    }
    private async void OnCompare(object sender, RoutedEventArgs e)
    {
        Pages.SelectedIndex = 4;
        await viewModel.ReadPreviewAsync();
    }

    private void OnExportClick(object sender, RoutedEventArgs e)
    {
        if (viewModel.Response is not { } resp) return;
        var dialog = new SaveFileDialog
        {
            Title = "导出信号质量报告 (CSV + JSON 证据)",
            Filter = "CSV 文件 (*.csv)|*.csv",
            FileName = $"eeg_signal_quality_{resp.RecordingKey}_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog() != true || !ReferenceEquals(resp, viewModel.Response)) return;
        File.WriteAllText(dialog.FileName, resp.CsvContent, new UTF8Encoding(false));
        File.WriteAllText(dialog.FileName + ".evidence.json", resp.EvidenceJson, new UTF8Encoding(false));
    }
}
