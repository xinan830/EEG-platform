using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SignalQualityCenterWindow : Window
{
    private readonly SignalQualityCenterViewModel viewModel;

    public SignalQualityCenterWindow(SignalQualityCenterViewModel viewModel)
    {
        this.viewModel = viewModel;
        DataContext = viewModel;
        InitializeComponent();
    }

    private async void OnAssessClick(object sender, RoutedEventArgs e) => await viewModel.AssessAsync();

    private void OnHeatmapCellClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: SignalQualityHeatmapCell cell })
            viewModel.SelectCell(cell);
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
