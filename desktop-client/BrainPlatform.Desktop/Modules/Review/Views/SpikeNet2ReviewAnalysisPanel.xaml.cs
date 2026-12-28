using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SpikeNet2ReviewAnalysisPanel : UserControl
{
    public SpikeNet2ReviewAnalysisPanel()
    {
        InitializeComponent();
        ScoreChart.SeekRequested += OnScoreChartSeekRequested;
    }

    private SpikeNet2ReviewViewModel? ResolveViewModel() =>
        (DataContext as ReviewAnalysisCardViewModel)?.SpikeNet2Analysis;

    private void OnScoreChartSeekRequested(double seconds)
    {
        ResolveViewModel()?.SeekToTimeRequested?.Invoke(seconds);
    }

    private async void OnExportJsonClick(object sender, RoutedEventArgs e) => await ExportAsync(false);
    private async void OnExportCsvClick(object sender, RoutedEventArgs e) => await ExportAsync(true);

    private async Task ExportAsync(bool csv)
    {
        var vm = ResolveViewModel();
        if (vm is null) return;
        try
        {
            var content = csv ? await vm.ExportCsvAsync() : await vm.ExportJsonAsync();
            if (content is null || vm != ResolveViewModel()) return;
            var ext = csv ? "csv" : "json";
            SaveWithDialog(content, $"spikenet2_ied_export.{ext}",
                $"{ext.ToUpperInvariant()} (*.{ext})|*.{ext}", new UTF8Encoding(csv));
        }
        catch (Exception ex)
        {
            vm.ReportActionError(ex);
        }
    }

    private static void SaveWithDialog(string content, string defaultName, string filter, Encoding encoding)
    {
        var dialog = new SaveFileDialog
        {
            FileName = defaultName,
            Filter = filter,
            AddExtension = true,
        };
        if (dialog.ShowDialog() == true)
            File.WriteAllText(dialog.FileName, content, encoding);
    }
}
